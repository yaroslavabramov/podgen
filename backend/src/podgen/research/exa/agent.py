"""The Exa Agent commission and conversion of its saved answer to a linked report."""

from decimal import Decimal

from podgen.domain.errors import ContractError
from podgen.research.hosted.contracts import LINE_SYNTHESIS, ResearchConfig
from podgen.research.hosted.exa_request import INSTRUCTIONS as INSTRUCTIONS
from podgen.research.hosted.exa_request import request as request
from podgen.research.hosted.state import status
from podgen.research.line.findings import Findings
from podgen.research.line.report import material, render

from .client import charge
from .contents import costs


class Agent:
    def __init__(self, client, sources):
        self.client, self.sources = client, sources

    def finish(self, journal, current, *, projection):
        key, value = current
        if value["status"] != "completed":
            return status(journal, projection=projection)
        # A freshly decoded response may have been withdrawn at receipt commit.
        # Its links are not authorized by the caller's access to the technical archive.
        sources = journal.for_generation()
        receipt_key = key + ":receipt"
        records = sources.get_many(("result", "manifest", receipt_key))
        if "result" in records:
            return status(journal, projection=projection)
        if receipt_key not in records:
            raise ContractError("exa_agent_receipt_missing")
        manifest = records["manifest"]
        config = ResearchConfig.model_validate(manifest["config"])
        expected = manifest["request"]["body"]
        echoed = value.get("request")
        if not isinstance(echoed, dict) or any(echoed.get(k) != expected[k] for k in ("query", "effort")):
            raise ContractError("exa_agent_response_mismatch")
        output = value.get("output")
        parsed = output.get("structured") if isinstance(output, dict) else None
        if not isinstance(parsed, dict) or not isinstance(parsed.get("findings"), list):
            raise ContractError("invalid_exa_structured_output")
        reader, indexer = self.sources(receipt_key)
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
        with sources.read_operation():
            sources.authorize(receipt_key)
            pages = costs(sources)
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
                receipt_ref=journal.ref(receipt_key).model_dump(mode="json"),
                raw_response_blob=records[receipt_key]["raw_response_blob"],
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
