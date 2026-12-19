"""Render complete declarations before pinning. Role binding only selects whole tools."""

from podgen.writing.prompts.text import text as prompt_text
from podgen.writing.source_arguments import function, reading_tools, search_tool

from . import runtime_tools as args
from .tools import ReadMaterial

KEY = "tool_instructions"
VERSION = "research-tool-instructions/4"


def search(*, policy, reports, repeated):
    within = prompt_text("research-tools", "within")
    if reports:
        within += " " + prompt_text("research-tools", "within.report_scope")
    return search_tool(
        retrieval=True,
        policy=policy,
        within=within,
        extra=prompt_text("research-tools", "repeats") if repeated else "",
    )


def readers(*, reports):
    yield from reading_tools()
    if reports:
        yield function(
            "read_material",
            ReadMaterial,
            prompt_text("research-tools", "read_material"),
        )


def research(*, anchored):
    return function(
        "request_research",
        args.AnchoredResearchRequest if anchored else args.ResearchRequest,
        prompt_text("research-tools", "request_research"),
    )


def navigation(*, reports, batched):
    if reports:
        yield function(
            "list_research_results",
            args.SourceCatalogPage,
            prompt_text("research-tools", "list_research_results"),
        )
        yield function(
            "list_research_sources",
            args.ResearchCitationPage,
            prompt_text("research-tools", "list_research_sources"),
        )
        yield function(
            "select_research_result",
            args.ResearchSelection,
            prompt_text("research-tools", "select_research_result"),
        )
    yield function(
        "list_sources",
        args.SourceCatalogPage,
        prompt_text("research-tools", "list_sources"),
    )
    yield function(
        "request_source",
        args.SourceRequest,
        prompt_text("research-tools", "request_source"),
    )
    if reports:
        yield research(anchored=False)
    receipts = "E/R" if reports else "E"
    order = (
        prompt_text("research-tools", "order.batched")
        if batched
        else prompt_text("research-tools", "order.not-batched")
    )
    yield function(
        "save_working_state",
        args.WorkingState,
        prompt_text("research-tools", "save_working_state").format(order=order),
        receipt_ids=prompt_text("research-tools", "save_working_state.receipt_ids").format(receipts=receipts),
    )
    yield function(
        "list_work_history",
        args.CatalogPage,
        prompt_text("research-tools", "list_work_history").format(receipts=receipts),
    )
    yield function(
        "read_work_history",
        args.HistoryRead,
        prompt_text("research-tools", "read_work_history").format(receipts=receipts),
    )
    if reports:
        yield function(
            "read_research_result",
            args.ResearchRead,
            prompt_text("research-tools", "read_research_result"),
        )


def declarations(*, policy, reports, batched):
    return dict(
        definitions=[
            search(policy=policy, reports=reports, repeated=False),
            *readers(reports=reports),
            *navigation(reports=reports, batched=batched),
        ],
        fact_search_sources=search(policy=policy, reports=reports, repeated=True),
        fact_request_research=research(anchored=True),
    )
