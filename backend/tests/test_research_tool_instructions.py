"""Inspect the tools sent to providers independently of the tool renderer and its validator."""

import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from uuid import uuid4

import pytest

from podgen.domain.errors import ContractError
from podgen.runtime.editorial.invocation.research import normal_request
from podgen.runtime.editorial.turns import request_payload
from podgen.runtime.evaluation.preview import preview_request
from podgen.runtime.models.messages_wire import messages_request
from podgen.runtime.models.research_window import checkpoint_request
from podgen.runtime.requests import source_tool_contract as contract
from podgen.writing.projections import role_payload
from podgen.writing.prompts import research_runtime
from podgen.writing.research_materials import fact_source_mode
from tests.support.research_navigation_contract import _plan, _profile
from tests.support.research_navigation_contract import research_materials as materials_fixture


@pytest.fixture
def materials():
    return materials_fixture.__wrapped__()


@pytest.fixture
def current(materials):
    return contract.create(materials)


def by_name(tools):
    names = {tool.get("name") or tool["type"]: tool for tool in tools}
    assert len(names) == len(tools)
    return names


def assert_search(tools, *, fact, reports):
    tool = tools["search_sources"]
    description = tool["description"]
    schema = tool.get("input_schema") or tool["parameters"]
    fields = schema["properties"]
    assert set(fields) == set(schema["required"]) == {"query", "within"}
    assert "meaning or wording" in description and "read_source" in description
    assert "independent confirmation" in description and "absence" in description
    assert ("previous_result" in description) == fact
    query = fields["query"]["description"]
    assert "language most likely to match the sources" in query and "Cross-language" in query
    assert "exact names" in query and "1000 characters and 128 tokens" in query
    scope = fields["within"]["description"]
    assert "all readable" in scope and "S document" in scope
    assert ("research_contents" in scope) == reports
    assert "specific passage" in tools["read_source"]["description"]
    assert "Wait for the match" in tools["read_source"]["description"]
    continuation = tools["continue_search"]
    page = continuation.get("input_schema") or continuation["parameters"]
    assert set(page["properties"]) == {"ref"}
    assert "next_page" in page["properties"]["ref"]["description"]
    for name in ("search_sources", "read_source", "continue_search"):
        text = json.dumps(tools[name])
        assert "passage.read_id" not in text and "Cite " not in text
        assert "result_version" not in text and "aliases_of" not in text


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
        assert "within=null" in text
        assert "alongside independent" in text
        assert "one self-contained question" in text
        assert "only in working notes" in text
    payload = request_payload(body)
    if stage == "draft":
        sections = {row["material_id"]: row for row in payload["research_contents"]}
        selected = payload["support"][0]
        assert set(selected) == {"card_id", "text"}
        section = sections[selected["card_id"]]
        assert section["title"] and section["reported_source_ids"] == ["S11"]
        assert "SELECTED_SECTION_TAIL" in selected["text"]
    entry = payload["source_bibliography" if stage == "fact-review" else "source_catalog"]
    assert entry["tool"] == "list_sources" and entry["offset"] == 0 and entry["version"] is None
    root = dict(stage=stage, invocation_id=uuid4())
    again = normal_request(body, body["input"], root, 1, current, profile.provider)
    assert again["tools"] == body["tools"]
    for request in (body, again):
        assert ("passage.read_id" in request["instructions"]) == (stage == "fact-review")
        if stage == "plan":
            assert request["instructions"] == body["instructions"]
            assert "request_research" in by_name(request["tools"])
        if profile.provider == "anthropic":
            request = messages_request(request)
        tools = by_name(request["tools"])
        assert_search(tools, fact=stage == "fact-review", reports=True)
        assert ("web_search" in tools) == (stage == "fact-review")
        assert ("select_research_result" in tools) == (stage == "plan")
        for name, fields in {
            "read_source": {"ref"},
            "read_material": {"ref", "context"},
            "read_research_result": {"ref"},
            "read_work_history": {"kind", "index", "page"},
        }.items():
            schema = tools[name].get("input_schema") or tools[name]["parameters"]
            assert set(schema["properties"]) == fields
            assert schema["additionalProperties"] is False
        assert "last after reads" in tools["save_working_state"]["description"]
    saved = checkpoint_request(
        again, instructions=research_runtime.from_manifest({research_runtime.KEY: research_runtime.pin()})
    )
    assert saved["tools"] == [by_name(body["tools"])["save_working_state"]]


def test_each_role_has_only_its_tools_across_concurrent_turns(current, materials):
    from podgen.runtime.requests.role_request import stage_prompt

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
        assert ("passage.read_id" in stage_prompt(stage, materials, current).body) == fact
        assert_search(offered, fact=fact, reports=True)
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
        source_tool_contract=restricted,
        stages=["fact-review"],
        fact_review_input_mode=fact_source_mode.VERSION,
    )
    tools = by_name(contract.role_definitions(contract.from_manifest(manifest), "fact-review", "openai"))
    assert set(tools) == fact_source_mode.ALLOWED_TOOLS | {"web_search"}
    assert_search(tools, fact=True, reports=False)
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

    payload = project(current)
    assert "source_catalog" not in payload
    assert payload["support"][0]["text"]


@pytest.mark.parametrize("key", ["definitions", "fact_search_sources", "tool_instructions"])
def test_changed_or_unversioned_descriptions_cannot_resume(current, key):
    if key == "tool_instructions":
        current.pop(key)
    else:
        tool = current[key][0] if key == "definitions" else current[key]
        tool["description"] = "Find passages."
    with pytest.raises(ContractError):
        contract.from_manifest(dict(behavior_profile="production/1", source_tool_contract=current))


@pytest.mark.parametrize("field", ["ref", "nonexistent"])
def test_field_guidance_has_exactly_one_owner(field):
    from podgen.writing.source_arguments import Read, function

    with pytest.raises(ContractError, match="invalid_tool_field_description"):
        function("read_source", Read, "Read.", **{field: "Replacement"})
