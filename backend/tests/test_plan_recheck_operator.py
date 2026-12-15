import json
from copy import deepcopy
from pathlib import Path
from runpy import run_path

import pytest

from podgen.runtime.evaluation.role_schema import response_schema

OPERATOR = Path(__file__).resolve().parents[2] / "evals/operator/editorial-judgment"
recheck = run_path(str(OPERATOR / "plan_recheck.py"))
adjudication = run_path(str(OPERATOR / "qualification_adjudication.py"))


def test_recheck_reconstructs_old_fields_and_only_assigns_required_work_to_its_owner():
    before = {"plan": {"route_summary": "Old route.", "notes": ["First.", "Second."]}}
    after = {"plan": {"route_summary": "Revised route.", "notes": ["First."]}}
    first = dict(targets=["/plan/route_summary"], observation="Repeated.", requested_change="Shorten it.")
    required = dict(**first, priority="important", preserve=[], material_refs=[])
    optional = dict(required, priority="optional")
    prior = {"findings": [optional], "decision": "accept"}
    tasks = recheck["assignments"]([optional, required], prior, {"findings": [first]})
    baseline = {
        "input": [{"role": "user", "content": [{"text": json.dumps({"candidate_plan": after})}]}],
        "instructions": "Read the plan.",
        "text": {"format": {"schema": response_schema("plan-review", "editorial-role-packets/1")}},
    }
    original = deepcopy(baseline)
    request = recheck["request"](
        baseline, role="ordinary", before=before, after=after, tasks=tasks, prior_review=prior
    )
    assert baseline == original
    payload = json.loads(request["input"][0]["content"][0]["text"])
    assert payload["candidate_plan"] == after
    check = payload["revision_check"]
    assert [a["task"] for a in check["assignments"]] == [optional, required]
    assert check["your_assignment_ids"] == []
    assert check["previous_values"] == [
        {"path": "/plan/route_summary", "previous": "Old route."},
        {"path": "/plan/notes", "previous": ["First.", "Second."]},
    ]
    with pytest.raises(ValueError, match="differ"):
        recheck["assignments"]([required, optional], prior, {"findings": [first]})


def test_unresolved_work_cannot_accept_and_an_independent_observation_can_be_dismissed():
    task = {"id": "Q1", "reading": "qualifications", "task": {"priority": "important"}}
    candidate = {"plan": {"route_summary": "The same warning."}}
    finding = dict(targets=["/plan/route_summary"], priority="important", origin="unresolved_assignment")
    result = dict(
        assignment_id="Q1", outcome="still_open", judgment="The warning survives.", followup_finding=0
    )
    review = {"findings": [finding], "assignment_results": [result], "decision": "revise"}
    check = recheck["verify_review"]
    kwargs = dict(role="qualifications", tasks=[task], candidate=candidate)
    assert "origin" not in check(review, **kwargs)["findings"][0]
    with pytest.raises(ValueError, match="required work"):
        check(dict(review, decision="accept"), **kwargs)
    with pytest.raises(ValueError, match="required finding"):
        check(dict(review, findings=[dict(finding, priority="optional")]), **kwargs)
    with pytest.raises(ValueError, match="disposition"):
        check(dict(review, assignment_results=[]), **kwargs)
    rows = [
        dict(candidate_id="C1", verdict="required", judgment="The warning survives.", followup_finding=0),
        dict(
            candidate_id="C2", verdict="dismissed", judgment="The attribution matters.", followup_finding=None
        ),
    ]
    adjudication["verify_candidates"](dict(review, candidate_results=rows), ["C1", "C2"])
    with pytest.raises(ValueError, match="missing required finding"):
        adjudication["verify_candidates"](
            dict(review, candidate_results=[dict(rows[0], followup_finding=None), rows[1]]), ["C1", "C2"]
        )


def test_independent_observations_are_bound_to_the_same_current_plan():
    current = {"output_language": "ru", "plan": {"route_summary": "Current."}}
    req = {"input": [{"role": "user", "content": json.dumps(dict(current, revision_check={}))}]}
    different = {"input": [{"role": "user", "content": json.dumps(dict(current, plan={}))}]}
    with pytest.raises(ValueError, match="this plan without history"):
        adjudication["adjudication_request"](req, different, {"findings": []})
