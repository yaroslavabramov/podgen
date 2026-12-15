from copy import deepcopy
from pathlib import Path
from runpy import run_path

import pytest
from pydantic import ValidationError

from podgen.runtime.evaluation.role_schema import response_schema

operator = run_path(
    str(Path(__file__).resolve().parents[2] / "evals/operator/editorial-judgment/combined_plan_review.py")
)
combined_schema = operator["combined_schema"]
planner_review = operator["planner_review"]


def test_combined_review_reuses_the_complete_finding_and_leaves_the_original_schema_intact():
    ordinary = response_schema("plan-review", "editorial-role-packets/1")
    original = deepcopy(ordinary)
    combined = combined_schema(ordinary)
    assert ordinary == original
    assert list(combined["properties"])[0] == "qualification_findings"
    assert set(combined["required"]) == {*ordinary["required"], "qualification_findings"}
    finding_type = ordinary["properties"]["findings"]["items"]
    assert combined["properties"]["qualification_findings"]["items"] == finding_type
    assert combined["$defs"] == ordinary["$defs"]


def test_planner_receives_every_note_and_the_verdict_covers_both_lists():
    qualification = {
        "targets": ["/plan/route_summary"],
        "priority": "important",
        "observation": "The route repeats the same limit.",
        "requested_change": "Give the sample size once.",
        "preserve": ["The size of the surveyed group."],
        "material_refs": [],
    }
    chronology = {
        **qualification,
        "targets": ["/plan/opening/approach"],
        "observation": "The reported dates reverse the order.",
        "requested_change": "Put the earlier event first.",
        "preserve": ["Both reported dates."],
        "material_refs": ["M1"],
    }
    wire = {
        "decision": "revise",
        "decision_reason": "Two passages need repair.",
        "listener_answer": "The listener follows the sequence of events.",
        "strengths": [],
        "qualification_findings": [qualification],
        "findings": [chronology],
        "research_requests": [],
        "duration_note": "Within the requested length.",
    }
    original = deepcopy(wire)
    assert planner_review(wire)["findings"] == [qualification, chronology]
    assert wire == original
    with pytest.raises(ValidationError, match="planning_accept_with_required_changes"):
        planner_review({**wire, "decision": "accept", "findings": []})
    clean = {**wire, "decision": "accept", "qualification_findings": [], "findings": []}
    assert planner_review(clean)["findings"] == []
    with pytest.raises(TypeError, match="Both review fields"):
        planner_review({key: value for key, value in clean.items() if key != "qualification_findings"})
