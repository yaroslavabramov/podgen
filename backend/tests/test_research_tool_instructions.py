"""Inspect the tools sent to providers independently of the tool renderer and its validator."""

import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from uuid import uuid4

import pytest

from podgen.domain.canonical import digest
from podgen.domain.errors import ContractError
from podgen.runtime.evaluation import source_tool_contract as contract
from podgen.runtime.evaluation.invocation.research_turn_request import normal_request
from podgen.runtime.evaluation.preview import preview_request
from podgen.runtime.evaluation.request_payload import request_payload
from podgen.runtime.models.messages_wire import messages_request
from podgen.runtime.models.research_window import checkpoint_request
from podgen.writing.behavior import resolve_behavior
from podgen.writing.projections import role_payload
from podgen.writing.research_materials import fact_source_mode
from tests.support.research_navigation_contract import BASELINE, _plan, _profile
from tests.support.research_navigation_contract import research_materials as materials_fixture


@pytest.fixture
def materials():
    return materials_fixture.__wrapped__()


@pytest.fixture
def current(materials):
    return contract.create(resolve_behavior(), materials)


def by_name(tools):
    names = {tool.get("name") or tool["type"]: tool for tool in tools}
    assert len(names) == len(tools)
    return names


def assert_search(tool, *, fact, reports):
    description = tool["description"]
    schema = tool.get("input_schema") or tool["parameters"]
    fields = schema["properties"]
    assert (
        set(fields)
        == set(schema["required"])
        == {"query", "within", "offset", "result_version", "aliases_of"}
    )
    assert "by words and meaning" in description
    assert "language most likely to match the sources" in description
    assert "Cross-language" in description and "output_language" not in description
    assert "exact names" in description
    assert "grouped, not independent confirmation" in description
    assert "Overlapping text variants" in description and "next_alias_page" in description
    assert "next_alias_page" in fields["aliases_of"]["description"]
    assert "bounded" in description and "absence" in description
    assert "result_version=null" in description and "next_offset" in description
    assert "read_source" in description and "E evidence" in description
    assert ("previous_result" in description) == fact
    assert "1000 characters and 128 model tokens" in fields["query"]["description"]
    scope = fields["within"]["description"]
    assert "all readable" in scope and "one retained document" in scope
    assert ("research_contents" in scope) == reports
    assert "card" not in scope


@pytest.mark.parametrize("stage", ["plan", "draft", "fact-review"])
def test_full_provider_request_and_next_turn(materials, current, stage):
    params = {
        "plan": {},
        "draft": dict(approved_plan=_plan(materials)),
        "fact-review": dict(
            draft=dict(utterances=[dict(speaker=materials.speaker_labels[0], text="A fact.")])
        ),
    }
    profile = _profile(stage)
    body = preview_request(uuid4(), stage, profile, materials, **params[stage])
    if stage == "plan":
        text = body["instructions"]
        assert "within=null" in text and "read_start" in text
        assert "Send it in a later turn" not in text
        assert "same turn as independent searches" in text
        assert text.index("without assigning minutes") < text.index("## Choose what to tell")
        assert "with and without each promising discovery" in text
        assert "Name the act and the scenes it lacks" not in text
    payload = request_payload(body)
    entry = payload["source_bibliography" if stage == "fact-review" else "source_catalog"]
    assert entry["tool"] == "list_sources" and entry["offset"] == 0 and entry["version"] is None
    root = dict(stage=stage, invocation_id=uuid4())
    again = normal_request(body, body["input"], root, 1, current, profile.provider)
    assert again["tools"] == body["tools"]
    for request in (body, again):
        if stage == "plan":
            assert request["instructions"] == body["instructions"]
            assert "request_research" in by_name(request["tools"])
        if profile.provider == "anthropic":
            request = messages_request(request)
        tools = by_name(request["tools"])
        assert_search(tools["search_sources"], fact=stage == "fact-review", reports=True)
        assert ("web_search" in tools) == (stage == "fact-review")
        assert ("select_research_result" in tools) == (stage == "plan")
        for name in ("read_work_history", "read_source", "read_research_result", "read_material"):
            assert "9600" in tools[name]["description"]
        assert "last after reads" in tools["save_working_state"]["description"]
    saved = checkpoint_request(again)
    assert saved["tools"] == [by_name(body["tools"])["save_working_state"]]


def test_each_role_has_only_its_tools_across_concurrent_turns(current):
    frozen = deepcopy(current)
    stages = [
        "plan",
        "plan-review",
        "plan-revise",
        "plan-review-revised",
        "plan-review-polished",
        "draft",
        "revise-1",
        "revise-3",
        "fact-review",
        "fact-review-2",
    ]

    def check(stage):
        provider = _profile(stage).provider
        offered = by_name(contract.role_definitions(current, stage, provider))
        planning, fact = stage.startswith("plan"), stage.startswith("fact-review")
        assert_search(offered["search_sources"], fact=fact, reports=True)
        assert ("anchors" in offered["request_research"]["parameters"]["properties"]) == fact
        assert ("web_search" in offered) == fact
        assert ("select_research_result" in offered) == planning
        offered["search_sources"]["parameters"].clear()

    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(check, stages * 3))
    assert current == frozen
    for stage in ("reader-review", "plan-qualifications", "plan-judgment", "plan-polish", "anchor-repair"):
        assert not contract.applies(stage, current)


def test_source_only_keeps_multilingual_search_without_report_actions(current):
    restricted = contract.source_only(current)
    manifest = dict(
        behavior_profile="production/1",
        source_tool_contract=restricted,
        stages=["fact-review"],
        fact_review_input_mode=fact_source_mode.VERSION,
    )
    tools = by_name(contract.role_definitions(contract.from_manifest(manifest), "fact-review", "openai"))
    assert set(tools) == fact_source_mode.ALLOWED_TOOLS | {"web_search"}
    assert_search(tools["search_sources"], fact=True, reports=False)
    for fragment in ("research_contents", "M identifier", "E/R", "read_material", "request_research"):
        assert fragment not in json.dumps(tools)


def test_recording_keeps_selected_text_without_offering_an_unavailable_tool(materials, current):
    def project(policy):
        return role_payload(
            "draft",
            materials,
            approved_plan=_plan(materials),
            research_navigation=contract.catalog_view(policy, recording=True),
        )

    archived = project(json.loads((BASELINE / "contract-v8.json").read_text()))
    assert archived.pop("source_catalog")["tool"] == "list_sources"
    assert project(current) == archived
    assert archived["support"][0]["text"]


@pytest.mark.parametrize("key", ["definitions", "fact_search_sources", "tool_instructions"])
def test_changed_or_unversioned_descriptions_cannot_resume(current, key):
    if key == "tool_instructions":
        current.pop(key)
    else:
        tool = current[key][0] if key == "definitions" else current[key]
        tool["description"] = "Find passages."
    with pytest.raises(ContractError):
        contract.from_manifest(dict(behavior_profile="production/1", source_tool_contract=current))


def test_pre_revision_tools_remain_exact_on_resume():
    old = json.loads((BASELINE / "contract-v8.json").read_text())
    restored = contract.from_manifest(
        dict(behavior_profile="production/1", source_tool_contract=deepcopy(old))
    )
    # Captured before the change, including late paging/history hints and missing capabilities.
    for stage, expected in {
        "plan": "83b3a726276f1e37ae184a7b02d01f79780ef99eda3b5dc21db2fbe5c0ce72b5",
        "draft": "951b2558117e2deaa859989b812e9b309c0baee4659926d35a785e812fad39c6",
        "fact-review": "8ce6d9ea289c060a770417af5d64c9610c2496adfc491510df57efceb7e21fb7",
    }.items():
        assert digest(contract.role_definitions(restored, stage, _profile(stage).provider)) == expected
    assert restored == old


@pytest.mark.parametrize("field", ["offset", "nonexistent"])
def test_field_guidance_has_exactly_one_owner(field):
    from podgen.writing.source_arguments import Search, function

    with pytest.raises(ContractError, match="invalid_tool_field_description"):
        function("search_sources", Search, "Find passages.", **{field: "Replacement"})


def test_first_catalog_resumes_with_original_query_language(current):
    from podgen.writing.research_materials import tool_catalog

    current[tool_catalog.KEY] = tool_catalog.OUTPUT_LANGUAGE
    current.update(contract._declarations(current))
    restored = contract.from_manifest(dict(behavior_profile="production/1", source_tool_contract=current))
    for stage, expected in {
        "plan": "c09928ee0823a3c4b1e953e1f8eced0b8a8f9a64452a19df44c985cd7677aaaa",
        "fact-review": "da865717c9cd44dc0657e7a80e4ca688c427c9fb8becc05e27b0314e373e3e57",
    }.items():
        assert digest(contract.role_definitions(restored, stage, "openai")) == expected
