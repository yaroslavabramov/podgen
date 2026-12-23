"""Tools for research-based writing."""

from copy import deepcopy

from podgen.domain.errors import ContractError
from podgen.domain.source_tools import RESEARCH_TOOLS
from podgen.research.materials.report_contract import KEY as REPORT_DELIVERY_KEY
from podgen.research.materials.report_contract import VERSION as REPORT_DELIVERY_VERSION
from podgen.runtime.models import compaction, web_search
from podgen.writing.model_policy import base_stage
from podgen.writing.research_materials import tool_catalog
from podgen.writing.research_materials.fact_navigation import KEY as NAVIGATION_KEY
from podgen.writing.research_materials.fact_navigation import VERSION as NAVIGATION_VERSION
from podgen.writing.research_materials.fact_navigation import enabled as navigation_enabled
from podgen.writing.research_materials.runtime_tools import (
    REPORT_SELECTION_STAGES,
    ROLE_TOOL_KEY,
    ROLE_TOOL_VERSION,
)

KEY = "source_tool_contract"
CURRENT_RESEARCH_VERSION = RESEARCH_TOOLS
RESEARCH_ROLES = (
    "plan",
    "plan-review",
    "plan-revise",
    "plan-review-revised",
    "plan-review-polished",
    "draft",
    "revise",
    "fact-review",
)


# Several independent tool calls may share one physical turn instead of one turn per call.
BATCH_KEY = "tool_call_batching"
BATCH_VERSION = "batched-tool-calls/1"


def batched(contract):
    return bool(contract)


def _research_tools(retrieval):
    tools = {
        "version": CURRENT_RESEARCH_VERSION,
        web_search.KEY: web_search.CURRENT,
        NAVIGATION_KEY: NAVIGATION_VERSION,
        REPORT_DELIVERY_KEY: REPORT_DELIVERY_VERSION,
        ROLE_TOOL_KEY: ROLE_TOOL_VERSION,
        BATCH_KEY: BATCH_VERSION,
        tool_catalog.KEY: tool_catalog.VERSION,
        "web_search_definition": dict(type="web_search", search_context_size="low"),
        "retrieval": retrieval,
        "max_read_chars": 9600,
        "default_read_chars": 9600,
        "context_policy": "provider-compaction/1",
    }
    tools.update(tool_catalog.declarations(policy=retrieval.get("retrieval_policy"), reports=True))
    return tools


def create():
    from podgen.retrieval.config import streaming_profile

    return _research_tools(streaming_profile())


def from_manifest(manifest):
    """Validate the saved contract on admission or preview. Stages read the bound value."""
    value = manifest.get(KEY)
    if not isinstance(value, dict) or value.get("version") != CURRENT_RESEARCH_VERSION:
        raise ContractError("unsupported_source_tool_contract")
    from podgen.retrieval.config import streaming_profiles

    if value.get("retrieval") not in streaming_profiles():
        raise ContractError("unsupported_durable_source_tool_contract")
    expected = _research_tools(value["retrieval"])
    if value.get("web_search_definition") != expected["web_search_definition"] or value.get(
        "fact_request_research"
    ) != expected.get("fact_request_research"):
        raise ContractError("fact_search_tool_definitions_changed")
    if value != expected:
        raise ContractError("durable_source_tool_definitions_changed")
    return value


def applies(stage, contract):
    if contract is None:
        return False
    return base_stage(stage) in RESEARCH_ROLES


def catalog_view(contract, *, recording=False):
    from podgen.writing.research_materials.views import CatalogView

    if not contract:
        return None
    return CatalogView.NO_TOOLS if recording else CatalogView.PAGE


def bind(body, stage, profile, contract):
    if applies(stage, contract):
        body.update(
            tools=role_definitions(contract, stage, profile.provider),
            tool_choice="auto",
            parallel_tool_calls=batched(contract),
        )
        compaction.configure(body, profile)
        if profile.provider == "openai":
            body["include"] = ["reasoning.encrypted_content"]
            if quick_search(contract, stage, profile.provider):
                body["include"].append("web_search_call.action.sources")
    return body


def instructions(body, stage, contract):
    if applies(stage, contract):
        from podgen.writing.research_materials.runtime_instructions import attach

        result = attach(
            body,
            anchored=anchored_research(contract, stage),
            planning_selection=stage in REPORT_SELECTION_STAGES,
        )
        if navigation_enabled(contract, stage):
            from podgen.writing.research_materials.fact_navigation import attach as attach_navigation

            result = attach_navigation(result)
        return result
    return body


def anchored_research(contract, stage):
    return base_stage(stage) == "fact-review"


def quick_search(contract, stage, provider):
    return provider == "openai" and anchored_research(contract, stage)


def role_definitions(contract, stage, provider):
    fact = anchored_research(contract, stage)
    replacements = {}
    if fact:
        replacements["request_research"] = contract["fact_request_research"]
        if navigation_enabled(contract, stage):
            replacements.update((tool["name"], tool) for tool in contract["fact_search_tools"])
    result = deepcopy(
        [
            replacements.get(tool["name"], tool)
            for tool in contract["definitions"]
            if tool["name"] != "select_research_result" or stage in REPORT_SELECTION_STAGES
        ]
    )
    if quick_search(contract, stage, provider):
        result.append(deepcopy(contract["web_search_definition"]))
    return result
