import json
from pathlib import Path
from runpy import run_path

import pytest

OPERATOR = Path(__file__).resolve().parents[2] / "evals/operator/editorial-judgment"
prepare = run_path(str(OPERATOR / "prepare_plan_copyedit.py"))["copyedit_request"]
apply_edits = run_path(str(OPERATOR / "apply_plan_copyedit.py"))["apply_copyedit"]


def test_complete_plan_and_separate_answer_key():
    source = json.loads((OPERATOR / "inputs/snow-revised-plan.json").read_text())
    request = prepare(source, "ru", "operator-model")
    prompt_input = json.loads(request["input"][0]["content"])
    assert prompt_input == {"output_language": "ru", "plan": source["plan"]}
    assert request["text"]["format"]["strict"]


def test_precise_deletion_leaves_the_survey_condition_and_source_intact():
    path = "/plan/acts/0/development"
    condition = "Of the surveyed students, 59% gave this answer when that was the most intimate contact."
    original = condition + " The survey does not settle the court case."
    source = {"plan": {"acts": [{"development": original, "material_refs": ["M1"]}]}}
    updated = apply_edits(
        source, [{"path": path, "before": "The survey does not settle the court case.", "after": ""}]
    )
    assert updated["plan"]["acts"] == [{"development": condition, "material_refs": ["M1"]}]
    assert source["plan"]["acts"][0]["development"] == original


def test_plan_and_request_pointers_address_the_same_original_field():
    source = {"plan": {"working_answer": "First. Second. Third."}}
    edits = [
        {"path": "/working_answer", "before": "First.", "after": "Opening."},
        {"path": "/plan/working_answer", "before": "Third.", "after": "Closing."},
    ]
    assert apply_edits(source, edits)["plan"]["working_answer"] == "Opening. Second. Closing."
    with pytest.raises(ValueError):
        apply_edits(source, [edits[0], {**edits[0], "path": "/plan/working_answer"}])
    assert source["plan"]["working_answer"] == "First. Second. Third."


@pytest.mark.parametrize(
    ("path", "before"),
    [
        ("/plan/opening/development", "sail"),
        ("/plan/opening/development", "text from a different plan"),
        ("/plan/opening/material_refs/0", "M1"),
        ("/plan/acts/0/title", "A crossing"),
        ("/acts/0/title", "A crossing"),
    ],
)
def test_invalid_or_ambiguous_change_cannot_partially_edit_a_plan(path, before):
    source = {
        "plan": {
            "opening": {"development": "Set sail, sail on.", "material_refs": ["M1"]},
            "acts": [{"title": "A crossing"}],
        }
    }
    with pytest.raises(ValueError):
        apply_edits(
            source,
            [
                {"path": "/plan/opening/development", "before": "Set", "after": "They set"},
                {"path": path, "before": before, "after": ""},
            ],
        )
    assert source["plan"]["opening"]["development"] == "Set sail, sail on."
