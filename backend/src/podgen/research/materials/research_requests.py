"""Suspend a check on a concrete research question and import its completed answer."""

import asyncio
from uuid import UUID, uuid5

from podgen.domain.errors import ContractError
from podgen.research.hosted.contracts import LINE_SYNTHESIS, ResearchConfig
from podgen.research.hosted.corpus_acquisition import acquire_corpus, document_url, same_document
from podgen.research.hosted.journal import ResearchJournal
from podgen.research.hosted.service import prepare
from podgen.sources.material_requests import MaterialResolution

from .admissions import DocumentAdmissions, admit_report
from .sections import source_mapping


def original_run(resolver, store):
    return ResearchJournal(store.repo, store.project, UUID(resolver.preparation["research_run_id"]))


def resolve_research(resolver, store, key, arguments, operation_id, guard, *, parent=None):
    original = original_run(resolver, store)
    if parent is None:
        parent = original.get("manifest")["config"]
    child = ResearchJournal(store.repo, store.project, uuid5(operation_id, "targeted-research"))
    episode_assignment = resolver.materials.packet.assignment.model_dump(mode="json")
    episode_assignment.pop("duration_estimate", None)
    targeted = arguments.get("research_contract") == "targeted-script-context/1"
    from podgen.research.line.commissions import commission

    from .targeted import INSTRUCTIONS

    line = commission(resolver.research_backend, bound=targeted)
    config = ResearchConfig(
        run_id=child.run_id,
        instructions=line.instructions if line else INSTRUCTIONS if targeted else parent["instructions"],
        profile=line.profile if line else parent["profile"],
        assignment=dict(
            user_request=arguments["question"],
            output_language=resolver.materials.output_language,
            scope=dict(source_mode="open_web"),
            reason=arguments["reason"],
            **(
                dict(
                    script_context={
                        k: v
                        for k, v in (arguments.get("script_context") or {}).items()
                        if k in {"anchors", "utterances"}
                    }
                )
                if targeted
                else dict(episode_assignment=episode_assignment)
            ),
            task="Resolve this specific open question; do not repeat the general episode research.",
        ),
    )
    manifest = prepare(child, config)
    handoff = dict(
        contract="targeted-research-handoff/2" if targeted else "targeted-research-handoff/1",
        **(dict(script_binding=arguments.get("script_context")) if targeted else {}),
        child_run_id=str(child.run_id),
        question=arguments["question"],
        reason=arguments["reason"],
        request_hash=manifest["request_hash"],
        parent_report_ref=original.ref("result").model_dump(mode="json"),
        request_ref=child.ref("manifest").model_dump(mode="json"),
    )
    store.put(key + ":handoff", handoff)
    result = child.get("result")
    if not result:
        return MaterialResolution(
            dict(
                status="pending",
                handoff_ref=store.ref(key + ":handoff").model_dump(mode="json"),
                **handoff,
                next_action="Complete the prepared targeted research job through hosted research, then resume this same check.",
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
    return _deliver(resolver, store, child, arguments, guard, source_map)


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
                resolver.restore(run_id=store.run_id, guard=guard),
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
    return _deliver(resolver, store, child, arguments, guard, list(sources.values()), reason)


def _deliver(resolver, store, child, arguments, guard, source_map, reason=None):
    report = admit_report(store, resolver.materials, child, arguments["question"], source_map)
    receipt = dict(
        status="unresolved" if reason else "resolved",
        report_id=report.source_id,
        title=report.title,
        reported_source_map=source_map,
        relationship="research_context_not_primary_source_evidence",
    )
    if reason:
        receipt["reason"] = reason
    return MaterialResolution(receipt, resolver.restore(run_id=store.run_id, guard=guard))
