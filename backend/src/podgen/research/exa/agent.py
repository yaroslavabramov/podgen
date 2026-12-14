"""The Exa Agent commission and conversion of its saved answer to a linked report."""

from decimal import Decimal

from podgen.domain.errors import ContractError
from podgen.research.hosted.brief import brief
from podgen.research.hosted.contracts import EXA_AGENT, LINE_SYNTHESIS, ResearchConfig
from podgen.research.hosted.state import status
from podgen.research.line.findings import Findings
from podgen.research.line.report import material, render

from .client import charge
from .contents import costs

INSTRUCTIONS = """Investigate one specific question for a nonfiction podcast. The reason explains which decision the answer should inform. Use the episode assignment for context.

Find the most direct evidence. Read the relevant passages of original documents, firsthand accounts or specialist studies. Check an alternative account if a disagreement could change the answer. Stop when you can answer the question or the available evidence runs out.

Summarize each finding in your own words. In what, describe the concrete evidence. In significance, explain how it bears on the question. Give the direct URL of the supporting document. Keep unresolved questions and limitations in leads. Leave findings empty if no source answers the question. Write in output_language and preserve URLs exactly."""


def _rows(*fields):
    return dict(
        type="array",
        items=dict(
            type="object",
            properties={field: dict(type="string") for field in fields},
            required=list(fields),
            additionalProperties=False,
        ),
    )


def request(config, payload):
    episode = payload.get("episode_assignment", {})
    task = dict(
        user_request=payload["user_request"],
        output_language=payload["output_language"],
        reason=payload.get("reason"),
        episode_assignment={
            k: episode[k]
            for k in ("title", "audience", "knowledge_cutoff", "required_topics", "excluded_topics")
            if episode.get(k)
        },
    )
    schema = dict(
        type="object",
        properties=dict(
            findings=_rows("title", "what", "significance", "url"),
            leads=_rows("description", "why_unconfirmed"),
        ),
        required=["findings", "leads"],
        additionalProperties=False,
    )
    return dict(
        kind=EXA_AGENT, body=dict(query=brief(config.instructions, task), effort="low", outputSchema=schema)
    )


class Agent:
    def __init__(self, client, sources):
        self.client, self.sources = client, sources

    def finish(self, journal, current, *, projection):
        key, value = current
        if value["status"] != "completed" or journal.get("result"):
            return status(journal, projection=projection)
        manifest = journal.get("manifest")
        config = ResearchConfig.model_validate(manifest["config"])
        expected = manifest["request"]["body"]
        echoed = value.get("request")
        if not isinstance(echoed, dict) or any(echoed.get(k) != expected[k] for k in ("query", "effort")):
            raise ContractError("exa_agent_response_mismatch")
        output = value.get("output")
        parsed = output.get("structured") if isinstance(output, dict) else None
        if not isinstance(parsed, dict) or not isinstance(parsed.get("findings"), list):
            raise ContractError("invalid_exa_structured_output")
        reader, indexer = self.sources()
        report = Findings(LINE_SYNTHESIS)
        accepted, rejected = report.add(parsed, {}, reader, 1)
        if rejected and not accepted:
            raise ContractError("invalid_exa_findings")
        step = dict(index=1, findings=accepted, rejected=rejected)
        report.bind_sources(reader)
        if indexer is not None:
            for admission in reader.admissions():
                indexer.add(admission)
            indexer.drain()
        text = render(config, report.items, report.leads)
        receipt = journal.get(key + ":receipt")
        pages = costs(journal)
        fee = charge(value)
        total = (
            None
            if fee is None or pages["unpriced_batches"]
            else float(fee + Decimal(str(pages["known_usd"])))
        )
        journal.put(
            "result",
            dict(
                contract="hosted-research-result/1",
                provider_job_id=value["id"],
                manifest_ref=journal.ref("manifest").model_dump(mode="json"),
                receipt_ref=journal.ref(key + ":receipt").model_dump(mode="json"),
                raw_response_blob=receipt["raw_response_blob"],
                report_text_blob=journal.blob(text.encode(), "text/markdown"),
                material=material(LINE_SYNTHESIS, report.items),
                usage=dict(
                    passes=[step],
                    closed=None,
                    agent=value.get("usage"),
                    agent_usd=float(fee) if fee is not None else None,
                    contents=pages,
                ),
                status="completed",
                cost_usd=total,
                cost_basis="exa_receipts" if total is not None else "exa_receipts_incomplete",
                line_research=dict(
                    version=LINE_SYNTHESIS,
                    findings=report.items,
                    rejected=report.rejected,
                    leads=report.leads,
                    indexing=dict(diagnostics=indexer.diagnostics) if indexer else None,
                ),
            ),
        )
        return status(journal, projection=projection)
