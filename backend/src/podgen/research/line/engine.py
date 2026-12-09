"""Durable passes over one research line.

Each paid turn is journalled before submission and its response before use, so a resume
replays saved work and never resubmits a turn whose outcome is unknown. Tool results are
saved before the next turn. Quotations are bound by code to the text the reader returned.
"""

import json
import re

from podgen.domain.errors import ContractError
from podgen.research.hosted.commission import authorized, now
from podgen.research.hosted.contracts import ResearchConfig
from podgen.runtime.evaluation import cost_budget

from .instructions import BUDGET_REACHED, READ_URL, TURNS_REACHED
from .report import render

RESULT_CONTRACT = "hosted-research-result/1"


def _key(index, turn, part):
    return f"line:{index}:{turn}:{part}"


def normalized(text):
    return re.sub(r"[\W_]+", "", text.casefold())


def locate(quote, text):
    """Exact character range of a quotation matched after normalization, or None."""
    wanted = normalized(quote)
    if not wanted:
        return None
    positions, letters = [], []
    for match in re.finditer(r"[^\W_]", text):
        folded = match.group().casefold()
        # casefold can expand a character; every produced character maps to its source.
        positions.extend([match.start()] * len(folded))
        letters.append(folded)
    found = "".join(letters).find(wanted)
    if found < 0:
        return None
    return positions[found], positions[found + len(wanted) - 1] + 1


def parse_output(text):
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ContractError("line_research_output_not_json")
    value = json.loads(text[start : end + 1])
    if not isinstance(value, dict) or not isinstance(value.get("findings"), list):
        raise ContractError("line_research_output_invalid")
    return value


def status(journal):
    result = journal.get("result")
    value = dict(run_id=str(journal.run_id), approved=journal.get("approval") is not None)
    if result:
        return dict(
            value,
            state="completed",
            result_ref=journal.ref("result").model_dump(mode="json"),
            cost_usd=result["cost_usd"],
            cost_basis=result["cost_basis"],
        )
    return dict(value, state="prepared")


def output_text(response):
    return "".join(
        part.get("text", "")
        for item in response.get("output", [])
        if item.get("type") == "message"
        for part in item.get("content", [])
        if part.get("type") == "output_text"
    )


def wait(client, body, indexer):
    """Submit one turn; while the provider works, embed admitted pages in this thread."""
    if indexer is None:
        return client.create(body)
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(client.create, body)
        while not future.done() and indexer.step():
            pass
        indexer.pause()
        return future.result()


class Pass:
    def __init__(self, journal, config, index, known, client, reader, guard, spent, indexer=None):
        self.journal, self.config, self.index = journal, config, index
        self.profile = config.profile
        self.known, self.client, self.reader, self.guard = known, client, reader, guard
        self.indexer = indexer
        self.spent = spent
        self.rates = dict(rates={self.profile.model: cost_budget.RATES[self.profile.model]})

    def payload(self):
        payload = dict(self.config.assignment)
        if self.known:
            payload["already_found"] = [dict(title=f["title"], what=f["what"]) for f in self.known]
        return json.dumps(payload, ensure_ascii=False)

    def body(self, turn, items, previous):
        over_budget = self.spent >= cost_budget.microusd(self.profile.max_usd)
        final = over_budget or turn >= self.profile.max_turns_per_pass
        if final:
            items = [*items, dict(role="user", content=BUDGET_REACHED if over_budget else TURNS_REACHED)]
        body = dict(
            model=self.profile.model,
            instructions=self.config.instructions,
            input=items,
            tools=[dict(type="web_search", search_context_size=self.profile.search_context_size), READ_URL],
            tool_choice="none" if final else "auto",
            reasoning=dict(effort=self.profile.reasoning_effort),
            include=["web_search_call.action.sources"],
            max_output_tokens=self.profile.max_output_tokens,
            store=True,
        )
        if previous:
            body["previous_response_id"] = previous
        return body, final

    def run(self):
        items, previous, reads = [dict(role="user", content=self.payload())], None, {}
        for turn in range(self.profile.max_turns_per_pass + 1):
            keys = [_key(self.index, turn, part) for part in ("request", "response", "tools")]
            saved = self.journal.get_many(keys)
            request, response, tools = (saved.get(k) for k in keys)
            if request is None:
                body, final = self.body(turn, items, previous)
                self.guard()
                self.journal.put(keys[0], dict(body=body, final=final, created_at=now()))
                request = dict(body=body, final=final)
            elif response is None:
                # The previous submission may have been charged; it is never sent again.
                return dict(state="outcome_unknown", turn=turn)
            if response is None:
                self.guard()
                value = wait(self.client, request["body"], self.indexer)
                self.journal.put(keys[1], dict(response=value, received_at=now()))
                response = dict(response=value)
            value = response["response"]
            self.spent += cost_budget.charge(self.rates, self.profile.model, value)
            if value.get("status") != "completed":
                return dict(
                    state="needs_attention", operation_error="line_research_" + str(value.get("status"))
                )
            calls = [item for item in value.get("output", []) if item.get("type") == "function_call"]
            if tools is None and calls:
                outputs = []
                for call in calls:
                    self.guard()
                    arguments = json.loads(call["arguments"])
                    outputs.append(
                        dict(
                            call_id=call["call_id"],
                            url=arguments["url"],
                            result=self.reader.read(
                                arguments["url"], arguments.get("start") or 0, self.profile.window_chars
                            ),
                        )
                    )
                self.journal.put(keys[2], dict(outputs=outputs))
                tools = dict(outputs=outputs)
            for row in (tools or {}).get("outputs", []):
                if row["result"].get("source_id"):
                    reads[row["url"]] = row["result"]["source_id"]
            if not calls or request["final"]:
                return dict(
                    state="completed", spent=self.spent, reads=reads, text=output_text(value), turns=turn + 1
                )
            items = [
                dict(
                    type="function_call_output",
                    call_id=row["call_id"],
                    output=json.dumps(row["result"], ensure_ascii=False),
                )
                for row in tools["outputs"]
            ]
            previous = value["id"]
        raise ContractError("line_research_turns_exhausted")


def verify(parsed, reads, reader, known):
    seen = {(normalized(f["quote"]), f["source_id"]) for f in known}
    accepted, rejected = [], []
    for item in parsed.get("findings", []):
        fields = {k: item.get(k) for k in ("title", "what", "significance", "url", "quote")}
        if not all(isinstance(v, str) and v.strip() for v in fields.values()):
            rejected.append(dict(fields, reason="incomplete_finding"))
            continue
        source_id = reads.get(fields["url"])
        if source_id is None:
            rejected.append(dict(fields, reason="url_not_read"))
            continue
        quote = normalized(fields["quote"])
        span = locate(fields["quote"], reader.text(source_id))
        if span is None:
            rejected.append(dict(fields, source_id=source_id, reason="quote_not_in_read_text"))
            continue
        if (quote, source_id) in seen:
            continue
        seen.add((quote, source_id))
        accepted.append(dict(fields, source_id=source_id, start=span[0], end=span[1]))
    leads = [
        dict(description=row["description"], why_unconfirmed=row.get("why_unconfirmed", ""))
        for row in parsed.get("leads", [])
        if isinstance(row, dict) and isinstance(row.get("description"), str)
    ]
    return accepted, rejected, leads


def advance(journal, client, reader, *, approval_if_missing=None, guard=lambda: None, indexer=None):
    with journal.lock():
        value = authorized(journal, approval_if_missing)
        config = ResearchConfig.model_validate(value["config"])
        if config.profile.provider != "line-research":
            raise ContractError("line_research_requires_line_profile")
        if journal.get("result"):
            return status(journal)
        profile, findings, rejected, leads, passes, spent = config.profile, [], [], [], [], 0
        for index in range(1, profile.max_passes + 1):
            outcome = Pass(journal, config, index, findings, client, reader, guard, spent, indexer).run()
            if outcome["state"] != "completed":
                return dict(
                    status(journal),
                    state=outcome["state"],
                    **{k: v for k, v in outcome.items() if k != "state"},
                )
            spent = outcome["spent"]
            new, wrong, found_leads = verify(
                parse_output(outcome["text"]), outcome["reads"], reader, findings
            )
            findings += new
            rejected += [dict(row, pass_index=index) for row in wrong]
            leads = found_leads or leads
            passes.append(dict(index=index, turns=outcome["turns"], findings=len(new), rejected=len(wrong)))
            if len(new) < profile.min_new_findings or spent >= cost_budget.microusd(profile.max_usd):
                break
        if indexer is not None:
            # Pages read before an interruption were admitted earlier; completed ones are skipped.
            for admission in reader.admissions():
                indexer.add(admission)
            indexer.drain()
        report = render(config, findings, leads)
        journal.put(
            "result",
            dict(
                contract=RESULT_CONTRACT,
                provider_job_id=None,
                manifest_ref=journal.ref("manifest").model_dump(mode="json"),
                report_text_blob=journal.blob(report.encode(), "text/markdown"),
                material=dict(
                    blocks=[],
                    reported_sources=[
                        dict(url=f["url"], origin="line_research_finding", evidence_status="read_and_quoted")
                        for f in findings
                    ],
                    source_list_scope="pages_read_and_quoted",
                    annotation_offsets="none",
                ),
                usage=dict(passes=passes),
                status="completed",
                cost_usd=spent / 1_000_000,
                cost_basis=cost_budget.VERSION + ":" + cost_budget.CHECKED_AT,
                line_research=dict(
                    version=profile.version,
                    findings=findings,
                    rejected=rejected,
                    leads=leads,
                    indexing=dict(diagnostics=indexer.diagnostics) if indexer is not None else None,
                ),
            ),
        )
        return status(journal)
