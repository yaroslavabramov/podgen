from copy import deepcopy
from uuid import uuid4

import pytest

from podgen.runtime.editorial.turns import request_payload
from podgen.runtime.editorial.workflow import stage_schema
from podgen.runtime.evaluation.preview import preview_request
from podgen.runtime.requests import source_tool_contract
from podgen.runtime.requests.role_request import stage_prompt
from podgen.writing.plan_editing import BLIND, ORDINARY, polish
from podgen.writing.plan_editing.readings import combine, direct
from podgen.writing.plan_editing.recheck import comparison, wire_comparison
from tests.support.research_navigation_contract import _plan, _profile
from tests.support.research_navigation_contract import research_materials as research_materials


def test_plan_readings_receive_only_their_own_review_duties(research_materials):
    tools = source_tool_contract.create(research_materials)
    for stage in (*ORDINARY, *BLIND):
        body = stage_prompt(stage, research_materials, tools).body
        fields = stage_schema(None, research_materials, stage, None)["properties"]
        if stage in ORDINARY:
            assert fields["duration_note"]["description"]
            assert "select_research_result" in body
        else:
            assert set(fields) == {"findings"}
            assert "select_research_result" not in body
        recheck = stage in ORDINARY[1:]
        assert ("assignment_results" in fields) == recheck
        assert ("your_assignment_ids" in body) == recheck
        if recheck:
            assert "duration_note" in body


@pytest.mark.parametrize("stage", ["plan-review-revised", "plan-review-polished"])
def test_plan_recheck_explains_how_to_link_unresolved_assignments(stage):
    form = stage_schema(None, None, stage, None)
    assignment = form["$defs"]["AssignmentResult"]["properties"]
    assert assignment["judgment"]["description"]
    assert "still_open" in assignment["followup_finding"]["description"]


def test_local_revision_only_applies_authorized_text_and_list_entries():
    plan = {"plan": {"acts": [{"act_id": "A1", "material_refs": ["M1"], "notes": ["keep", "cut", "cut"]}]}}
    tasks = [{"task": {"targets": ["/plan/acts/0/notes/1", "/plan/acts/0/notes/2"]}}]
    original = deepcopy(plan)
    fields = polish.fields(plan, tasks)
    reply = dict(
        complete=True,
        reason="Remove two repetitions.",
        fields=[dict(field=key, value=None) for key in fields],
    )
    assert polish.apply(plan, fields, reply)["plan"]["acts"][0]["notes"] == ["keep"]
    assert plan == original
    with pytest.raises(ValueError, match="field_mismatch"):
        polish.apply(plan, fields, dict(reply, fields=[reply["fields"][0]] * 2))
    assert polish.apply(plan, fields, dict(reply, complete=False, fields=[])) is None
    assert not polish.fields(plan, [{"task": {"targets": ["/plan/acts/0"]}}])
    assert not polish.fields(plan, [{"task": {"targets": ["/plan/acts/0/material_refs/0"]}}])


def test_blocking_research_keeps_its_original_request():
    usual = dict(
        decision="needs_research",
        decision_reason="Check the disputed count.",
        listener_answer="A route.",
        strengths=[],
        findings=[],
        duration_note="Paced.",
        research_requests=[
            dict(
                question="Which date?",
                why_needed="The answer changes the attribution.",
                affected_act_ids=[],
                material_refs=[],
                blocking=True,
            )
        ],
    )
    combined, tasks = combine(usual, None)
    assert combined == usual and not tasks


def test_previous_material_ids_use_the_same_aliases_as_the_current_plan():
    from podgen.writing.model_references import ModelReferences

    refs = ModelReferences("frozen", ("old", "new"))
    before = {"plan": {"acts": [{"material_refs": ["old"]}]}}
    after = {"plan": {"acts": [{"material_refs": ["new"]}]}}
    wire = wire_comparison(comparison(before, after, [], {}, "ordinary"), refs)
    assert wire["previous_values"] == [{"path": "/plan/acts/0/material_refs/0", "previous": "M1"}]


@pytest.fixture
def review_with_advice():
    suggestion = dict(
        targets=["/plan/main_question"],
        priority="optional",
        observation="The question is broad.",
        requested_change="Consider a more specific question.",
        preserve=[],
        material_refs=[],
    )
    return dict(
        decision="accept",
        decision_reason="Ready.",
        findings=[suggestion],
        research_requests=[],
        strengths=[],
        listener_answer="Clear.",
        duration_note="Fits.",
    )


def test_optional_advice_cannot_trigger_revision_or_expand_a_local_edit(review_with_advice):
    ordinary = review_with_advice
    accepted, tasks = combine(ordinary, direct({"findings": []}))
    assert accepted["decision"] == "accept" and tasks == []
    note = dict(targets=["/plan/working_answer"], observation="Repeated limit.", requested_change="Cut it.")
    revision, tasks = combine(ordinary, direct({"findings": [note]}))
    assert revision["decision"] == "revise" and ordinary["findings"][0] in revision["findings"]
    candidate = {"plan": {"main_question": "Why?", "working_answer": "Because."}}
    assert list(polish.fields(candidate, tasks).values()) == ["/plan/working_answer"]


def test_planner_gets_advice_without_a_recheck_assignment(research_materials, review_with_advice):
    candidate = _plan(research_materials)
    advice = review_with_advice["findings"][0]
    fix = dict(advice, priority="important", observation="Missing premise.", requested_change="Add context.")
    ordinary = dict(review_with_advice, decision="revise", findings=[advice, fix])
    review, tasks = combine(ordinary, None)
    request = preview_request(
        uuid4(),
        "plan-revise",
        _profile("plan-revise"),
        research_materials,
        candidate=candidate,
        plan_review=review,
    )
    delivered = request_payload(request)["revision_guidance"]["findings"]
    assert delivered == [fix, advice]
    history = comparison(candidate, candidate, tasks, ordinary, "ordinary")
    assert history["your_assignment_ids"] == ["G1"]
    assert [row["task"] for row in history["assignments"]] == [fix]


def test_direct_policy_sends_every_qualification_observation_to_the_planner_without_judgment():
    reading = dict(
        findings=[
            dict(
                targets=["/plan/acts/0/title"], observation="Needless denial.", requested_change="Remove it."
            )
        ]
    )
    qualified = direct(reading)
    assert qualified["decision"] == "revise" and qualified["findings"][0]["priority"] == "important"
    ordinary = dict(
        decision="accept",
        decision_reason="Fine.",
        findings=[],
        research_requests=[],
        strengths=[],
        listener_answer="x",
        duration_note="x",
    )
    combined, tasks = combine(ordinary, qualified)
    assert combined["decision"] == "revise" and [t["reading"] for t in tasks] == ["qualifications"]
    last = direct(reading, final=True)
    assert last["decision"] == "accept" and last["findings"][0]["priority"] == "optional"
    closing, closing_tasks = combine(ordinary, last)
    assert closing["decision"] == "accept" and closing_tasks == []
