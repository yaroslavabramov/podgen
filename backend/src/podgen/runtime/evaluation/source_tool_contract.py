"""Versioned orchestration and frozen tool declarations; no inference for historical manifests."""

from copy import deepcopy

from podgen.domain.errors import ContractError
from podgen.research.materials.report_navigation import KEY as REPORT_DELIVERY_KEY
from podgen.research.materials.report_navigation import VERSIONS as REPORT_DELIVERY_VERSIONS
from podgen.runtime.models import research_window, web_search
from podgen.runtime.models.search_argument_errors import KEY as SEARCH_ARGUMENT_KEY
from podgen.runtime.models.search_argument_errors import VERSION as SEARCH_ARGUMENT_VERSION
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

from .reading_workflow import base_stage

KEY = "source_tool_contract"
LEGACY_VERSION = "frozen-corpus-tools/1"
FINAL_TURN_VERSION = "frozen-corpus-tools/2"
READ_BUDGET_VERSION = "frozen-corpus-tools/3"
VERSION = "frozen-corpus-tools/4"
RESEARCH_VERSION = "frozen-corpus-tools/5"
PAGED_RESEARCH_VERSION = "frozen-corpus-tools/6"
DURABLE_RESEARCH_VERSION = "frozen-corpus-tools/7"
CURRENT_RESEARCH_VERSION = "frozen-corpus-tools/8"
DURABLE_VERSIONS = (DURABLE_RESEARCH_VERSION, CURRENT_RESEARCH_VERSION)
RESEARCH_VERSIONS = (RESEARCH_VERSION, PAGED_RESEARCH_VERSION, *DURABLE_VERSIONS)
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


# /8 added features independently. The last supported version is the one pinned on new runs.
_FEATURES = {
    SEARCH_ARGUMENT_KEY: ((SEARCH_ARGUMENT_VERSION,), "unsupported_search_argument_policy"),
    web_search.KEY: (web_search.VERSIONED, "unsupported_web_search_receipt_contract"),
    NAVIGATION_KEY: ((NAVIGATION_VERSION,), "unsupported_fact_research_navigation"),
    REPORT_DELIVERY_KEY: (REPORT_DELIVERY_VERSIONS, "unsupported_targeted_report_delivery"),
    ROLE_TOOL_KEY: ((ROLE_TOOL_VERSION,), "unsupported_role_tool_scope"),
    research_window.FACT_KEY: ((research_window.MEASURED,), "unsupported_fact_context_policy"),
    BATCH_KEY: ((BATCH_VERSION,), "unsupported_tool_call_batching"),
    tool_catalog.KEY: (tool_catalog.VERSIONS, "unsupported_tool_instructions"),
}


def _declarations(contract):
    restricted = fact_source_mode.KEY in contract
    if tool_catalog.KEY not in contract:
        from .legacy_source_tools import declarations

        return declarations(contract, sources_only=restricted)
    if contract[tool_catalog.KEY] not in tool_catalog.VERSIONS:
        raise ContractError("unsupported_tool_instructions")
    return tool_catalog.declarations(
        version=contract[tool_catalog.KEY],
        policy=contract["retrieval"].get("retrieval_policy"),
        reports=not restricted,
        batched=batched(contract),
    )


def create(behavior, materials=None):
    research = (
        materials is not None and getattr(materials.packet, "contract", None) == "research-editorial-input/1"
    )
    if research and behavior.name != "production/1":
        raise ContractError("research_materials_require_production_behavior")
    if behavior.name != "production/1":
        return None
    from podgen.retrieval.config import profile
    from podgen.writing.source_tools import definitions

    if research:
        from podgen.retrieval.config import streaming_profile
        from podgen.runtime.models.research_history_view import VERSION as history_view

        contract = dict(
            version=CURRENT_RESEARCH_VERSION,
            **{key: versions[-1] for key, (versions, _) in _FEATURES.items()},
            web_search_definition=dict(type="web_search", search_context_size="low"),
            retrieval=streaming_profile(),
            max_read_chars=9600,
            default_read_chars=9600,
            context_policy="durable-model-window/1",
            history_view=history_view,
        )
        return dict(contract, **_declarations(contract))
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
    value = manifest.get(KEY)
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ContractError("unsupported_source_tool_contract")
    if value.get("version") in DURABLE_VERSIONS:
        return validate_durable(manifest, value)
    fields = {"version", "definitions", "max_model_turns", "max_tool_calls"}
    if value.get("version") in (FINAL_TURN_VERSION, READ_BUDGET_VERSION, VERSION, *RESEARCH_VERSIONS):
        fields.add("final_turn")
        if value.get("final_turn") != "structured_without_tools":
            raise ContractError("invalid_source_tool_contract")
    if value.get("version") in (VERSION, *RESEARCH_VERSIONS):
        from podgen.retrieval.config import validate

        fields.add("retrieval")
        validate(value.get("retrieval"))
    if value.get("version") in (READ_BUDGET_VERSION, VERSION, *RESEARCH_VERSIONS):
        fields.add("max_read_chars")
        if type(value.get("max_read_chars")) is not int or value["max_read_chars"] != 9600:
            raise ContractError("invalid_source_tool_contract")
    if value.get("version") == PAGED_RESEARCH_VERSION:
        fields.add("default_read_chars")
        if type(value.get("default_read_chars")) is not int or value["default_read_chars"] != 9600:
            raise ContractError("invalid_source_tool_contract")
    if (
        manifest.get("behavior_profile") != "production/1"
        or value.get("version")
        not in (*RESEARCH_VERSIONS, VERSION, READ_BUDGET_VERSION, FINAL_TURN_VERSION, LEGACY_VERSION)
        or set(value) != fields
    ):
        raise ContractError("unsupported_source_tool_contract")
    if (
        not isinstance(value["definitions"], list)
        or not value["definitions"]
        or any(
            type(value[key]) is not int or value[key] <= 0 for key in ("max_model_turns", "max_tool_calls")
        )
    ):
        raise ContractError("invalid_source_tool_contract")
    names = []
    for tool in value["definitions"]:
        if (
            not isinstance(tool, dict)
            or tool.get("type") != "function"
            or not isinstance(tool.get("name"), str)
            or not isinstance(tool.get("parameters"), dict)
        ):
            raise ContractError("invalid_source_tool_contract")
        names.append(tool["name"])
    if len(set(names)) != len(names):
        raise ContractError("invalid_source_tool_contract")
    if value["version"] in RESEARCH_VERSIONS and set(names) != {
        "search_sources",
        "read_source",
        "read_material",
    }:
        raise ContractError("invalid_source_tool_contract")
    return value


def applies(stage, contract):
    if contract is None:
        return False
    roles = RESEARCH_ROLES if contract["version"] in RESEARCH_VERSIONS else ROLES
    return base_stage(stage) in roles


def catalog_view(contract, *, recording=False):
    from podgen.writing.research_materials.views import CatalogView

    if not contract or contract["version"] not in DURABLE_VERSIONS:
        return None
    if tool_catalog.KEY not in contract:
        return CatalogView.LEGACY_PAGE
    return CatalogView.NO_TOOLS if recording else CatalogView.PAGE


def bind(body, stage, profile, contract):
    if applies(stage, contract):
        body.update(
            tools=role_definitions(contract, stage, profile.provider),
            tool_choice="auto",
            parallel_tool_calls=batched(contract),
        )
        if contract["version"] in DURABLE_VERSIONS:
            body["metadata"]["podgen_context_policy"] = window_policy(contract, stage)
        if profile.provider == "openai":
            body["include"] = ["reasoning.encrypted_content"]
            if quick_search(contract, stage, profile.provider):
                body["include"].append("web_search_call.action.sources")
    return body


def validate_durable(manifest, value):
    from podgen.retrieval.config import STREAMING_PROFILE, streaming_profile

    fields = {"version", "definitions", "retrieval", "max_read_chars", "default_read_chars", "context_policy"}
    if value["version"] == CURRENT_RESEARCH_VERSION:
        fields.update({"fact_request_research", "web_search_definition"})
    for key, (supported, error) in _FEATURES.items():
        if key in value:
            if value["version"] != CURRENT_RESEARCH_VERSION or value[key] not in supported:
                raise ContractError(error)
            fields.add(key)
    if tool_catalog.KEY in value:
        fields.add("fact_search_sources")
    if fact_source_mode.KEY in value:
        mode = value[fact_source_mode.KEY]
        if (
            mode != fact_source_mode.VERSION
            or manifest.get(fact_source_mode.KEY) != mode
            or manifest.get("stages") != ["fact-review"]
        ):
            raise ContractError("invalid_fact_review_input_mode")
        fields.add(fact_source_mode.KEY)
    history_view = value.get("history_view")
    if "history_view" in value:
        if history_view != "research-work-history/1":
            raise ContractError("unsupported_research_history_view")
        fields.add("history_view")

    if (
        manifest.get("behavior_profile") != "production/1"
        or set(value) != fields
        or value["retrieval"] not in (STREAMING_PROFILE, streaming_profile())
        or value["context_policy"] != "durable-model-window/1"
        or type(value["max_read_chars"]) is not int
        or value["max_read_chars"] != 9600
        or type(value["default_read_chars"]) is not int
        or value["default_read_chars"] != 9600
    ):
        raise ContractError("unsupported_durable_source_tool_contract")
    if value["version"] == CURRENT_RESEARCH_VERSION and value["web_search_definition"] != dict(
        type="web_search", search_context_size="low"
    ):
        raise ContractError("fact_search_tool_definitions_changed")
    if tool_catalog.KEY in value and (
        not history_view or NAVIGATION_KEY not in value or ROLE_TOOL_KEY not in value
    ):
        raise ContractError("durable_source_tool_definitions_changed")
    expected = _declarations(value)
    if value.get("fact_request_research") != expected.get("fact_request_research"):
        raise ContractError("fact_search_tool_definitions_changed")
    if any(value[key] != declaration for key, declaration in expected.items()):
        raise ContractError("durable_source_tool_definitions_changed")
    if NAVIGATION_KEY in value and history_view != "research-work-history/1":
        raise ContractError("unsupported_fact_research_navigation")
    return value


def instructions(body, stage, contract):
    if contract is not None and contract["version"] in DURABLE_VERSIONS and applies(stage, contract):
        from podgen.writing.research_materials.runtime_instructions import attach

        result = attach(
            body,
            anchored=anchored_research(contract, stage),
            planning_selection=offers_report_selection(contract, stage),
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
    return (
        contract["version"] == CURRENT_RESEARCH_VERSION
        and base_stage(stage) == "fact-review"
        and provider == "openai"
    )


def offers_report_selection(contract, stage):
    return ROLE_TOOL_KEY not in contract or stage in REPORT_SELECTION_STAGES


def source_only(contract):
    """Derive an independent experiment contract. Never edit a bound request's tools."""
    restricted = deepcopy(contract)
    restricted[fact_source_mode.KEY] = fact_source_mode.VERSION
    restricted.update(_declarations(restricted))
    return restricted


def role_definitions(contract, stage, provider):
    current = tool_catalog.KEY in contract
    if current and contract[tool_catalog.KEY] not in tool_catalog.VERSIONS:
        raise ContractError("unsupported_tool_instructions")
    fact = anchored_research(contract, stage)
    replacements = {}
    if fact:
        replacements["request_research"] = contract["fact_request_research"]
        if current and history_enabled(contract, stage):
            replacements["search_sources"] = contract["fact_search_sources"]
    result = deepcopy(
        [
            replacements.get(tool["name"], tool)
            for tool in contract["definitions"]
            if tool["name"] != "select_research_result" or offers_report_selection(contract, stage)
        ]
    )
    if not current and (fact or history_enabled(contract, stage)):
        from .legacy_source_tools import fact_hints

        fact_hints(
            result,
            paging=fact and contract.get(SEARCH_ARGUMENT_KEY) == SEARCH_ARGUMENT_VERSION,
            history=history_enabled(contract, stage),
        )
    if quick_search(contract, stage, provider):
        result.append(deepcopy(contract["web_search_definition"]))
    return result
