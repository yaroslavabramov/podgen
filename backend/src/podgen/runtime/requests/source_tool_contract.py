"""Tools for document-based writing and research-based writing."""

from copy import deepcopy

from podgen.domain.errors import ContractError
from podgen.research.materials.report_contract import KEY as REPORT_DELIVERY_KEY
from podgen.research.materials.report_contract import VERSION as REPORT_DELIVERY_VERSION
from podgen.runtime.models import research_window, web_search
from podgen.runtime.models.search_argument_errors import KEY as SEARCH_ARGUMENT_KEY
from podgen.runtime.models.search_argument_errors import VERSION as SEARCH_ARGUMENT_VERSION
from podgen.writing.model_policy import base_stage
from podgen.writing.research_materials import fact_source_mode, tool_catalog
from podgen.writing.research_materials.fact_navigation import KEY as NAVIGATION_KEY
from podgen.writing.research_materials.fact_navigation import VERSION as NAVIGATION_VERSION
from podgen.writing.research_materials.fact_navigation import enabled as navigation_enabled
from podgen.writing.research_materials.fact_navigation import history_enabled
from podgen.writing.research_materials.runtime_tools import (
    REPORT_SELECTION_STAGES,
    ROLE_TOOL_KEY,
    ROLE_TOOL_VERSION,
)

KEY = "source_tool_contract"
VERSION = "frozen-corpus-tools/4"
CURRENT_RESEARCH_VERSION = "frozen-corpus-tools/8"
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
ROLES = ("draft", "revise", "fact-review")


# Several independent tool calls may share one physical turn instead of one turn per call.
BATCH_KEY = "tool_call_batching"
BATCH_VERSION = "batched-tool-calls/1"


def batched(contract):
    return bool(contract) and contract.get(BATCH_KEY) == BATCH_VERSION


def _research_tools(retrieval, *, sources_only=False):
    from podgen.runtime.models.research_history_view import VERSION as history_view

    tools = {
        "version": CURRENT_RESEARCH_VERSION,
        SEARCH_ARGUMENT_KEY: SEARCH_ARGUMENT_VERSION,
        web_search.KEY: web_search.CURRENT,
        NAVIGATION_KEY: NAVIGATION_VERSION,
        REPORT_DELIVERY_KEY: REPORT_DELIVERY_VERSION,
        ROLE_TOOL_KEY: ROLE_TOOL_VERSION,
        research_window.FACT_KEY: research_window.MEASURED,
        BATCH_KEY: BATCH_VERSION,
        tool_catalog.KEY: tool_catalog.VERSION,
        "web_search_definition": dict(type="web_search", search_context_size="low"),
        "retrieval": retrieval,
        "max_read_chars": 9600,
        "default_read_chars": 9600,
        "context_policy": "durable-model-window/1",
        "history_view": history_view,
    }
    tools.update(
        tool_catalog.declarations(
            policy=retrieval.get("retrieval_policy"), reports=not sources_only, batched=True
        )
    )
    if sources_only:
        tools[fact_source_mode.KEY] = fact_source_mode.VERSION
    return tools


def create(behavior, materials=None):
    research = (
        materials is not None and getattr(materials.packet, "contract", None) == "research-editorial-input/1"
    )
    if research and behavior.name != "production/1":
        raise ContractError("research_materials_require_production_behavior")
    if behavior.name != "production/1":
        return None
    from podgen.retrieval.config import profile
    from podgen.writing.source_arguments import definitions

    if research:
        from podgen.retrieval.config import streaming_profile

        return _research_tools(streaming_profile())
    retrieval = profile()
    return dict(
        version=VERSION,
        definitions=definitions(retrieval=True, retrieval_policy=retrieval.get("retrieval_policy")),
        retrieval=retrieval,
        max_model_turns=12,
        max_tool_calls=24,
        final_turn="structured_without_tools",
        max_read_chars=9600,
    )


def from_manifest(manifest):
    """Validate the saved contract on admission or preview. Stages read the bound value."""
    value = manifest.get(KEY)
    if value is None:
        return None
    if not isinstance(value, dict) or manifest.get("behavior_profile") != "production/1":
        raise ContractError("unsupported_source_tool_contract")
    if value.get("version") == CURRENT_RESEARCH_VERSION:
        from podgen.retrieval.config import streaming_profiles

        if value.get("retrieval") not in streaming_profiles():
            raise ContractError("unsupported_durable_source_tool_contract")
        restricted = fact_source_mode.KEY in value
        if restricted and (
            manifest.get(fact_source_mode.KEY) != fact_source_mode.VERSION
            or manifest.get("stages") != ["fact-review"]
        ):
            raise ContractError("invalid_fact_review_input_mode")
        expected = _research_tools(value["retrieval"], sources_only=restricted)
        if value.get("web_search_definition") != expected["web_search_definition"] or value.get(
            "fact_request_research"
        ) != expected.get("fact_request_research"):
            raise ContractError("fact_search_tool_definitions_changed")
        if value != expected:
            raise ContractError("durable_source_tool_definitions_changed")
        return value
    if value.get("version") != VERSION:
        raise ContractError("unsupported_source_tool_contract")
    from podgen.retrieval.config import validate

    validate(value.get("retrieval"))
    if (
        not isinstance(value.get("definitions"), list)
        or not value["definitions"]
        or value.get("final_turn") != "structured_without_tools"
        or value.get("max_read_chars") != 9600
        or any(
            type(value.get(key)) is not int or value[key] <= 0
            for key in ("max_model_turns", "max_tool_calls")
        )
    ):
        raise ContractError("invalid_source_tool_contract")
    return value


def applies(stage, contract):
    if contract is None:
        return False
    roles = RESEARCH_ROLES if contract["version"] == CURRENT_RESEARCH_VERSION else ROLES
    return base_stage(stage) in roles


def catalog_view(contract, *, recording=False):
    from podgen.writing.research_materials.views import CatalogView

    if not contract or contract["version"] != CURRENT_RESEARCH_VERSION:
        return None
    return CatalogView.NO_TOOLS if recording else CatalogView.PAGE


def bind(body, stage, profile, contract):
    if applies(stage, contract):
        body.update(
            tools=role_definitions(contract, stage, profile.provider),
            tool_choice="auto",
            parallel_tool_calls=batched(contract),
        )
        if contract["version"] == CURRENT_RESEARCH_VERSION:
            body["metadata"]["podgen_context_policy"] = window_policy(contract, stage)
        if profile.provider == "openai":
            body["include"] = ["reasoning.encrypted_content"]
            if quick_search(contract, stage, profile.provider):
                body["include"].append("web_search_call.action.sources")
    return body


def instructions(body, stage, contract):
    if contract is not None and contract["version"] == CURRENT_RESEARCH_VERSION and applies(stage, contract):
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


def window_policy(contract, stage):
    if anchored_research(contract, stage) and research_window.FACT_KEY in contract:
        return contract[research_window.FACT_KEY]
    return contract["context_policy"]


def anchored_research(contract, stage):
    return contract["version"] == CURRENT_RESEARCH_VERSION and base_stage(stage) == "fact-review"


def quick_search(contract, stage, provider):
    return provider == "openai" and anchored_research(contract, stage)


def source_only(contract):
    """Derive an independent experiment contract. Never edit a bound request's tools."""
    return _research_tools(deepcopy(contract["retrieval"]), sources_only=True)


def role_definitions(contract, stage, provider):
    fact = anchored_research(contract, stage)
    replacements = {}
    if fact:
        replacements["request_research"] = contract["fact_request_research"]
        if history_enabled(contract, stage):
            replacements["search_sources"] = contract["fact_search_sources"]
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
