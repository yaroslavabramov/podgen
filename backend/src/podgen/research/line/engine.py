"""Durable passes over one research line.

Each attempt of a paid turn is journalled before submission and its outcome after, so a
resume replays saved work for free. A provider rejection is retried at no charge. An
attempt without an answer may have been charged: it is counted at its largest possible
price and replaced by a new attempt, because one lost turn costs cents and a line that
can never continue costs the episode. Repeated failures stop this invocation and leave
the line resumable. Quotations are bound by code to the text the reader returned.
"""

import json
import re
import time

from podgen.domain.errors import ContractError
from podgen.research.hosted.commission import authorized, now
from podgen.research.hosted.contracts import ResearchConfig
from podgen.runtime.evaluation import cost_budget

from .errors import Rejected, Unknown
from .instructions import BUDGET_REACHED, READ_URL, TURNS_REACHED
from .report import render

RESULT_CONTRACT = "hosted-research-result/1"
# Consecutive failed attempts before this invocation stops and waits for a resume.
MAX_FAILURES = 3
# Uncertain attempts may exceed the line budget; at this multiple the line closes with what it has.
HARD_BUDGET = 2
# A provider that keeps refusing or dropping requests across resumes closes the line the same way.
MAX_FAILED_ATTEMPTS = 12


def _key(index, turn, part, attempt=0):
    return f"line:{index}:{turn}:{part}" + (f":{attempt}" if attempt else "")


class Health:
    """Attempt accounting shared by the passes of one line."""

    def __init__(self, sleep):
        self.sleep, self.failures, self.uncertain, self.rejected, self.incomplete = sleep, 0, 0, 0, 0

    def failed(self):
        self.failures += 1
        if self.failures < MAX_FAILURES:
            self.sleep(2**self.failures)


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
        try:
            while not future.done() and indexer.step():
                pass
            indexer.pause()
        except Exception as error:
            # Indexing is preparation. The paid answer must still reach the journal.
            indexer.fail(error)
        return future.result()


class Pass:
    def __init__(
        self, journal, profile, request, index, known, client, reader, guard, spent, indexer=None, health=None
    ):
        self.journal, self.profile, self.index = journal, profile, index
        self.request = request
        self.known, self.client, self.reader, self.guard = known, client, reader, guard
        self.indexer, self.health = indexer, health or Health(lambda seconds: None)
        self.spent, self.context_tokens = spent, 0
        self.rates = dict(
            rates={self.profile.model: cost_budget.RATES[self.profile.model]},
            web_search_reserved_calls=cost_budget.WEB_SEARCH_RESERVED_CALLS,
        )

    def largest_charge(self, body):
        """Upper bound for an attempt whose usage never arrived."""
        added = len(json.dumps(body["input"], ensure_ascii=False))  # at most one token per character
        return cost_budget.reservation(
            self.rates,
            self.profile.model,
            self.context_tokens + added,
            self.profile.max_output_tokens,
            web_search=True,
        )

    def exchange(self, turn, items, previous):
        """The completed response of this turn, or None when the provider keeps failing."""
        attempt = 0
        while True:
            keys = [_key(self.index, turn, part, attempt) for part in ("request", "response", "failure")]
            saved = self.journal.get_many(keys)
            request, response, failure = (saved.get(k) for k in keys)
            fresh = request is None
            if fresh:
                if self.health.failures >= MAX_FAILURES:
                    return None
                body, final = self.body(turn, items, previous)
                self.guard()
                self.journal.put(keys[0], dict(body=body, final=final, created_at=now()))
                request = dict(body=body, final=final)
                try:
                    value = wait(self.client, body, self.indexer)
                except Rejected as error:
                    failure = dict(
                        outcome="rejected",
                        status=error.status,
                        transient=error.transient,
                        error=error.message,
                        at=now(),
                    )
                    self.journal.put(keys[2], failure)
                    if not error.transient:
                        raise ContractError(f"line_research_request_rejected_{error.status}") from error
                except Unknown as error:
                    failure = dict(outcome="unknown", error=str(error), at=now())
                    self.journal.put(keys[2], failure)
                else:
                    response = dict(response=value, received_at=now())
                    self.journal.put(keys[1], response)
            if response is None:
                if failure is not None and failure["outcome"] == "rejected":
                    self.health.rejected += 1
                else:
                    # Unanswered, or interrupted before any outcome was saved.
                    self.health.uncertain += 1
                    self.spent += self.largest_charge(request["body"])
                if fresh:
                    self.health.failed()
                attempt += 1
                continue
            value = response["response"]
            self.spent += cost_budget.charge(self.rates, self.profile.model, value)
            if value.get("status") != "completed":
                # A failed or truncated generation is charged and replaced.
                self.health.incomplete += 1
                if fresh:
                    self.health.failed()
                attempt += 1
                continue
            if fresh:
                self.health.failures = 0
            self.context_tokens = value["usage"]["input_tokens"] + value["usage"]["output_tokens"]
            return request, value

    def payload(self):
        payload = dict(self.request["payload"])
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
            instructions=self.request["instructions"],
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
            answered = self.exchange(turn, items, previous)
            if answered is None:
                return dict(state="provider_unavailable", spent=self.spent, turn=turn)
            request, value = answered
            tools_key = _key(self.index, turn, "tools")
            tools = self.journal.get(tools_key)
            calls = [item for item in value.get("output", []) if item.get("type") == "function_call"]
            replayed = tools is not None
            if tools is None and calls:
                self.guard()
                arguments = [read_arguments(call) for call in calls]
                requests = [(url, start) for url, start in arguments if url]
                results = iter(self.reader.read_many(requests, self.profile.window_chars))
                outputs = []
                for call, (url, _) in zip(calls, arguments, strict=True):
                    result = (
                        next(results)
                        if url
                        else dict(status="invalid_arguments", error="read_url needs a url and a start offset")
                    )
                    outputs.append(dict(call_id=call["call_id"], url=url, result=result))
                self.journal.put(tools_key, dict(outputs=outputs))
                tools = dict(outputs=outputs)
            for row in (tools or {}).get("outputs", []):
                source_id = row["result"].get("source_id")
                if source_id and replayed:
                    # The journal keeps the name the reading run gave the page; this run may differ.
                    source_id = self.reader.source_for(row["url"], source_id)
                if source_id:
                    reads[row["url"]] = source_id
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


def read_arguments(call):
    """A model can send malformed arguments; that is a tool error, never a stopped line."""
    try:
        arguments = json.loads(call.get("arguments") or "")
        url, start = arguments["url"], arguments.get("start") or 0
    except (ValueError, TypeError, KeyError):
        return None, 0
    if not isinstance(url, str) or not url.strip() or type(start) is not int or start < 0:
        return None, 0
    return url, start


def verify(parsed, reads, reader, known):
    seen = {(normalized(f["quote"]), f["source_id"]) for f in known}
    accepted, rejected = [], []
    for item in parsed.get("findings", []):
        if not isinstance(item, dict):
            rejected.append(dict(reason="incomplete_finding"))
            continue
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
        for row in (parsed.get("leads") if isinstance(parsed.get("leads"), list) else [])
        if isinstance(row, dict) and isinstance(row.get("description"), str)
    ]
    return accepted, rejected, leads


def advance(
    journal, client, reader, *, approval_if_missing=None, guard=lambda: None, indexer=None, sleep=time.sleep
):
    with journal.lock():
        value = authorized(journal, approval_if_missing)
        config = ResearchConfig.model_validate(value["config"])
        if config.profile.provider != "line-research":
            raise ContractError("line_research_requires_line_profile")
        if journal.get("result"):
            return status(journal)
        profile, findings, rejected, leads, passes, spent = config.profile, [], [], [], [], 0
        health, closed = Health(sleep), None
        for index in range(1, profile.max_passes + 1):
            outcome = Pass(
                journal,
                profile,
                value["request"],
                index,
                findings,
                client,
                reader,
                guard,
                spent,
                indexer,
                health,
            ).run()
            spent = outcome["spent"]
            if outcome["state"] != "completed":
                if spent >= HARD_BUDGET * cost_budget.microusd(profile.max_usd):
                    # Unanswered attempts consumed the line's money: keep what earlier passes verified.
                    closed = "budget_consumed_by_unanswered_attempts"
                elif health.rejected + health.uncertain + health.incomplete >= MAX_FAILED_ATTEMPTS:
                    closed = "provider_unavailable_repeatedly"
                else:
                    return dict(status(journal), state=outcome["state"], turn=outcome["turn"])
                break
            try:
                parsed = parse_output(outcome["text"])
            except (ContractError, ValueError):
                # The answer is saved and paid; replaying it cannot change it. Keep earlier passes.
                passes.append(dict(index=index, turns=outcome["turns"], output_error="not_findings_json"))
                break
            new, wrong, found_leads = verify(parsed, outcome["reads"], reader, findings)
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
                usage=dict(
                    passes=passes,
                    uncertain_attempts=health.uncertain,
                    rejected_attempts=health.rejected,
                    incomplete_responses=health.incomplete,
                    closed=closed,
                ),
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
