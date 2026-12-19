"""Render complete declarations before pinning. Role binding only selects whole tools."""

from podgen.writing.prompts.text import text as prompt_text
from podgen.writing.retrieval_policy import GROUPING, search_model
from podgen.writing.source_arguments import HYBRID_QUERY, Read, function

from . import runtime_tools as args
from .tools import ReadMaterial

KEY = "tool_instructions"
VERSION = "research-tool-instructions/2"

# The retrieval capability is independent of which documents a role can see.
SEARCH = prompt_text("research-tools", "search")
PAGING = prompt_text("research-tools", "paging")
REPEATS = prompt_text("research-tools", "repeats")
WITHIN = prompt_text("research-tools", "within")
REPORT_SCOPE = prompt_text("research-tools", "within.report_scope")
PAGE_END = prompt_text("research-tools", "page_end")


def search(*, policy, reports, repeated):
    model = search_model(persistent=True, policy=policy)
    instructions = [SEARCH, PAGING]
    if policy:
        instructions.append(GROUPING)
    if repeated:
        instructions.append(REPEATS)
    return function(
        "search_sources",
        model,
        " ".join(instructions),
        query=HYBRID_QUERY,
        within=f"{WITHIN} {REPORT_SCOPE}" if reports else WITHIN,
    )


def readers(*, reports):
    yield function(
        "read_source",
        Read,
        prompt_text("research-tools", "read_source"),
        source_id=prompt_text("research-tools", "source_id"),
    )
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
        start=prompt_text("research-tools", "start"),
        end=PAGE_END,
    )
    if reports:
        yield function(
            "read_research_result",
            args.ResearchRead,
            prompt_text("research-tools", "read_research_result"),
            start=prompt_text("research-tools", "start"),
            end=PAGE_END,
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
