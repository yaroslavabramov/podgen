"""Suspend a check on a concrete research question and import its completed answer."""

import asyncio
from uuid import uuid5

from podgen.domain.errors import ContractError
from podgen.research.hosted.contracts import LINE_SYNTHESIS
from podgen.research.hosted.corpus_acquisition import acquire_corpus
from podgen.research.hosted.urls import document_url, same_document
from podgen.research.instructions import text as research_text
from podgen.sources.material_requests import MaterialResolution

from .admissions import DocumentAdmissions, admit_report
from .sections import source_mapping


def resolve_research(resolver, store, key, arguments, operation_id, guard):
    from podgen.research.line.commissions import commission

    from .followup import open_job

    targeted = arguments.get("research_contract") == "targeted-script-context/1"
    line = commission(resolver.research_backend, bound=targeted)
    child, handoff, result = open_job(resolver, store, key, arguments, operation_id, line)
    if not result:
        return MaterialResolution(
            dict(
                status="pending",
                handoff_ref=store.ref(key + ":handoff").model_dump(mode="json"),
                **handoff,
                next_action=research_text("materials", "targeted_job.next_action"),
            )
        )
    guard()
    if targeted and not (line and resolver.report_delivery is None):
        # A bound answer is delivered as a retained report whoever researched it. The researcher's
        # report is findings, not the hosted answer document, so it needs report delivery.
        from .targeted_resolution import resolve

        return resolve(resolver, store, key, child, arguments, guard)
    if line:
        return admit_line_result(resolver, store, child, result, arguments, guard)
    acquisition = resolver.config.model_copy(update={"reuse_selection_ids": []})
    acquired = asyncio.run(
        acquire_corpus(
            child, uuid5(operation_id, "targeted-research-sources"), acquisition, acquire=resolver.acquire
        )
    )
    report = child.bytes("result", result["report_text_blob"]).decode("utf-8")
    numbered = source_mapping(report)
    source_map = []
    admissions = DocumentAdmissions(store, resolver.materials)
    for row in acquired["sources"]:
        guard()
        try:
            url = document_url(row["reported_url"])
        except (ValueError, ContractError):
            url = row["reported_url"]
        known = next(
            (
                s
                for s in resolver.materials.packet.sources
                if s.document and same_document(s.reported_url, url)
            ),
            None,
        )
        admitted = None if known else admissions.admit(url, row["acquisition"])
        source_map.append(
            dict(
                reported_url=row["reported_url"],
                report_numbers=[n for n, item in numbered.items() if item["url"] == row["reported_url"]],
                source_id=known.source_id if known else admitted.source_id if admitted else None,
                availability=known.status if known else row["acquisition"]["status"],
            )
        )
    return _deliver(resolver, store, child, result, arguments, guard, source_map)


def admit_line_result(resolver, store, child, result, arguments, guard):
    """Only deliver an X identifier when there is material for the planner to open."""
    line = result["line_research"]
    reason = None
    if line["version"] == LINE_SYNTHESIS and not line["findings"]:
        if not line["leads"]:
            usage = result["usage"]
            reason = usage["closed"] or (
                "invalid_research_response"
                if line["rejected"] or any("output_error" in p for p in usage["passes"])
                else "no_findings"
            )
            return MaterialResolution(
                dict(status="unresolved", reason=reason, title=arguments["question"]),
                store.catalog.snapshot(guard),
            )
        reason = "open_leads_only"
    sources = {}
    for item in line["findings"]:
        sources[item["url"]] = dict(
            reported_url=item["url"],
            report_numbers=[],
            source_id=item["source_id"],
            availability="available" if item["source_id"] else "unavailable",
        )
    return _deliver(resolver, store, child, result, arguments, guard, list(sources.values()), reason)


def _deliver(resolver, store, child, result, arguments, guard, source_map, reason=None):
    report = admit_report(store, resolver.materials, child, arguments["question"], source_map, result=result)
    receipt = dict(
        status="unresolved" if reason else "resolved",
        report_id=report.source_id,
        title=report.title,
        reported_source_map=source_map,
        relationship="research_context_not_primary_source_evidence",
    )
    if reason:
        receipt["reason"] = reason
    return MaterialResolution(receipt, store.catalog.snapshot(guard))
