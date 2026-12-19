"""Acquire only the narrow answer's cited documents and validate its literal excerpts."""

from podgen.domain.errors import ContractError
from podgen.research.instructions import text as research_text
from podgen.sources.material_requests import MaterialResolution

from .admissions import admit_report

VERSION = "targeted-research-validation/2"


def resolve(resolver, store, key, child, arguments, guard):
    if getattr(resolver, "report_delivery", None) is not None:
        from .report_delivery import resolve as deliver_report

        return deliver_report(resolver, store, child, arguments, guard)
    from .targeted import handoff, parse, validated_excerpts

    report = child.bytes("result", child.get("result")["report_text_blob"]).decode("utf-8")
    try:
        answer = parse(report)
    except ContractError as error:
        return _unfinished(
            resolver,
            store,
            guard,
            dict(
                status="unresolved",
                error=error.code,
                question=arguments["question"],
                next_action=research_text("materials", "targeted.invalid_answer.next_action"),
            ),
        )
    if not answer.evidence:
        return _unfinished(
            resolver,
            store,
            guard,
            dict(
                status="unresolved",
                question=arguments["question"],
                answer=answer.answer,
                limitations=answer.limitations,
                next_action=research_text("materials", "targeted.no_excerpt.next_action"),
            ),
        )
    from .targeted_sources import originals

    sources, source_map = originals(resolver, store, answer, guard)
    unavailable = [row for row in source_map if row["source_id"] is None]
    excerpts, rejected = validated_excerpts(answer, sources)
    if rejected:
        return _unfinished(
            resolver,
            store,
            guard,
            dict(
                contract="targeted-research-partial-evidence/1",
                status="unresolved" if excerpts or not unavailable else "unavailable",
                error="targeted_research_evidence_unavailable" if unavailable else rejected[0]["error"],
                question=arguments["question"],
                unverified_answer=answer.answer,
                limitations=answer.limitations,
                excerpts=excerpts,
                rejected_evidence=rejected,
                sources=source_map,
                relationship="validated_source_locations_not_read_receipts",
                next_action=research_text("materials", "targeted.unverified.next_action"),
            ),
        )
    summary = handoff(answer, excerpts)
    store.put(key + ":answer", summary)
    admitted_report = admit_report(store, resolver.materials, child, arguments["question"], source_map)
    return MaterialResolution(
        dict(
            status="resolved",
            validation_contract=VERSION,
            report_id=admitted_report.source_id,
            title=admitted_report.title,
            **summary,
        ),
        store.catalog.snapshot(guard),
    )


def _unfinished(resolver, store, guard, result):
    return MaterialResolution(dict(result, validation_contract=VERSION), store.catalog.snapshot(guard))
