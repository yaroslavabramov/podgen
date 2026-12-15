from copy import deepcopy

import pytest

from podgen.writing.plan_editing import polish
from podgen.writing.plan_editing.readings import combine, qualify
from podgen.writing.plan_editing.recheck import comparison, wire_comparison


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


def test_confirmed_finding_preserves_all_locations_from_independent_reading():
    plan = {"plan": {"a": "first", "b": "again"}}
    note = dict(targets=["/plan/a", "/plan/b"], requested_change="Keep one.", observation="Repeats.")
    judgment = dict(
        decision="revise",
        assignment_results=[],
        candidate_results=[
            dict(
                candidate_id="C1",
                verdict="required",
                judgment="The repetition is audible.",
                followup_finding=0,
            )
        ],
        findings=[dict(note, targets=["/plan/a"], priority="important", origin="previously_present")],
    )
    result = qualify(judgment, plan, {"findings": [note]}, [])
    assert result["findings"][0]["targets"] == note["targets"]
    with pytest.raises(ValueError, match="exactly one"):
        qualify(dict(judgment, candidate_results=[]), plan, {"findings": [note]}, [])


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


def test_direct_policy_sends_every_qualification_observation_to_the_planner_without_judgment():
    from podgen.writing.plan_editing import DIRECT, JUDGMENT, VERSION, stages
    from podgen.writing.plan_editing.readings import combine, direct

    assert not set(stages(policy=DIRECT)) & set(JUDGMENT)
    assert set(JUDGMENT) <= set(stages(policy=VERSION))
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
    try:
        combined, tasks = combine(ordinary, qualified)
    except Exception as error:  # the ordinary review schema owns its own required fields
        raise AssertionError(error) from error
    assert combined["decision"] == "revise" and [t["reading"] for t in tasks] == ["qualifications"]
    last = direct(reading, final=True)
    assert last["decision"] == "accept" and last["findings"][0]["priority"] == "optional"
    closing, closing_tasks = combine(ordinary, last)
    assert closing["decision"] == "accept" and closing_tasks == []
