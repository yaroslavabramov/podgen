"""Independent observations, their editorial dispositions, and the planner's actual assignment."""

from copy import deepcopy
from typing import Literal

from pydantic import Field

from ..planning_roles import PlanReviewFinding, PlanReviewOutput, _validate_target
from ..revision.assignment import required
from ..revision.verification import AssignmentResult
from ..roles import FullText, RoleOutput
from . import contains_prose
from .adjudication import CandidateResult, verify_candidates
from .recheck import assignments, verify_review


class Observation(RoleOutput):
    targets: list[FullText] = Field(min_length=1)
    observation: FullText
    requested_change: FullText


class IndependentReading(RoleOutput):
    findings: list[Observation]

    def verify(self, candidate):
        for finding in self.findings:
            for pointer in finding.targets:
                if not contains_prose(pointer):
                    raise ValueError("qualification_target_outside_plan")
                _validate_target(candidate, pointer)


Origin = Literal[
    "unresolved_assignment", "introduced_or_regression", "context_or_evidence_changed", "previously_present"
]


class RecheckedFinding(PlanReviewFinding):
    origin: Origin


class RecheckedOrdinary(PlanReviewOutput):
    assignment_results: list[AssignmentResult]
    findings: list[RecheckedFinding]


class JudgmentFinding(Observation):
    priority: Literal["important", "optional"]
    origin: Origin


class QualificationJudgment(RoleOutput):
    candidate_results: list[CandidateResult]
    assignment_results: list[AssignmentResult]
    decision: Literal["revise", "accept"]
    findings: list[JudgmentFinding]


def observations(reading):
    return [{"id": f"C{i}", "observation": finding} for i, finding in enumerate(reading["findings"], 1)]


def qualify(raw, candidate, blind, tasks):
    verdict = QualificationJudgment.model_validate(raw).model_dump(mode="json")
    candidates = {row["id"]: row["observation"] for row in observations(blind)}
    verify_candidates(verdict, candidates)
    reviewed = verify_review(verdict, candidate=candidate, role="qualifications", tasks=tasks)
    for row in verdict["candidate_results"]:
        if row["verdict"] == "required":
            item = reviewed["findings"][row["followup_finding"]]
            item["targets"] = list(
                dict.fromkeys([*item["targets"], *candidates[row["candidate_id"]]["targets"]])
            )
    for item in reviewed["findings"]:
        item.update(preserve=[], material_refs=[])
    return reviewed


def direct(reading, *, final=False):
    """Every independent qualification observation is planner work; the planner keeps what it must.

    The last editorial round has no further revision. Its observations stay on record as
    optional notes, so remaining wording cannot fail an otherwise accepted plan."""
    findings = [
        dict(
            targets=list(item["targets"]),
            priority="optional" if final else "important",
            observation=item["observation"],
            requested_change=item["requested_change"],
            preserve=[],
            material_refs=[],
        )
        for item in reading["findings"]
    ]
    return {"decision": "revise" if findings and not final else "accept", "findings": findings}


def combine(ordinary, qualified):
    """Hand the planner only mandatory work. Archive each complete reading separately."""
    notes = qualified["findings"] if qualified else []
    general = [f for f in ordinary["findings"] if required(f)]
    focused = [f for f in notes if required(f)]
    findings = general + focused
    combined = deepcopy(ordinary)
    combined["findings"] = findings
    if ordinary["decision"] == "accept" and focused:
        combined["decision"] = "revise"
        combined["decision_reason"] = " ".join(f["observation"] for f in focused)
    PlanReviewOutput.model_validate(combined)
    tasks = assignments(findings, {"findings": general}, {"findings": focused})
    return combined, tasks
