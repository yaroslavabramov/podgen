"""Deliver any completed textual research as context without acquiring its whole bibliography."""

from podgen.domain.errors import ContractError
from podgen.research.instructions import text as research_text
from podgen.sources.material_requests import MaterialResolution

from .admissions import admit_report
from .report_contract import KEY, VERSION
from .report_navigation import (
    excerpt_range,
    passage_sources,
    reading_links,
    reported_links,
    source_links,
)


def resolve(resolver, store, child, arguments, guard):
    result = child.get("result")
    if not result or result.get("status") != "completed":
        raise ContractError("research_report_delivery_requires_completed_result")
    text = child.bytes("result", result["report_text_blob"]).decode("utf-8")
    if not text.strip():
        raise ContractError("research_empty_document")
    mapping = reported_links(text, result.get("material", {}))
    guard()
    report = admit_report(
        store,
        resolver.materials,
        child,
        arguments["question"],
        mapping,
        delivery_contract=resolver.report_delivery,
    )
    admissions = store.catalog.snapshot(guard)
    start, end = excerpt_range(text, arguments["question"])
    # The receipt owns this exact delivery. Later admissions may improve source navigation,
    # but cannot replace the report bytes, question or delivered excerpt.
    from types import SimpleNamespace

    view = source_links(
        mapping, SimpleNamespace(packet=resolver.materials.packet, runtime_admissions=admissions)
    )
    return MaterialResolution(
        dict(
            status="resolved",
            **{KEY: resolver.report_delivery},
            **(dict(reported_source_count=len(mapping)) if resolver.report_delivery == VERSION else {}),
            report_id=report.source_id,
            title=report.title,
            report_excerpt=dict(text=text[start:end], start=start, end=end),
            sources=passage_sources(text[start:end], view),
            **reading_links(report.source_id, start, end),
            relationship="research_context_not_primary_source_evidence",
            next_action=research_text("materials", "report_excerpt.next_action"),
        ),
        admissions,
    )


def terminal_result(delivery):
    """Return material for another reading when the reviewer can inspect an original."""
    if delivery.get(KEY) == VERSION:
        source_count = delivery.get("reported_source_count")
        if type(source_count) is not int or source_count < 0:
            raise ContractError("invalid_research_report_source_count")
        if not source_count:
            return dict(delivery, status="unresolved")
    return delivery
