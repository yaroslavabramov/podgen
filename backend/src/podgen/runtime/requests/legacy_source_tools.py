"""Exact declarations for unmarked durable runs, independent of current argument models."""

import json

from podgen.retrieval.config import diverse
from podgen.runtime.models.search_argument_errors import PAGING
from podgen.writing.prompts.composition import read
from podgen.writing.research_materials.fact_source_mode import ALLOWED_TOOLS


def declarations(contract, *, sources_only=False):
    # Fresh JSON per operation. Never return shared mutable tools to a request.
    archive = json.loads(read("runtime/research-tools.json", historical=True))
    tools = archive["standard"]
    if sources_only:
        tools = {k: v for k, v in tools.items() if k in ALLOWED_TOOLS}
        tools.update(archive["sources"])
    if diverse(contract["retrieval"]):
        tools.update(archive["sources_grouped" if sources_only else "grouped"])
    if contract.get("history_view"):
        tools.update(archive["sources_history" if sources_only else "history"])
    result = dict(definitions=list(tools.values()))
    if "fact_request_research" in contract:
        result["fact_request_research"] = archive["anchored"]
    return result


def fact_hints(tools, *, paging, history):
    """Legacy /8 applied these additions after binding, outside the persisted declarations."""
    for tool in tools:
        if tool["name"] == "search_sources":
            if paging:
                tool["description"] += PAGING
            if history:
                tool["description"] += (
                    " Repeated hits include previous_result: a history index and same_text or same_location_new_excerpt. A repeated location may show a new quotation; this is not a reading receipt."
                )
        if history and tool["name"] == "read_work_history":
            tool["description"] += (
                " Read at most 9600 characters: end=null selects one page; follow next_start."
            )
            tool["parameters"]["properties"]["end"]["description"] = (
                "Exclusive character end, at most start+9600; null selects one page. Follow next_start."
            )
