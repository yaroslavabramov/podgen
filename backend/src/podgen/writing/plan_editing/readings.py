"""Independent observations, their editorial dispositions, and the planner's actual assignment."""

from copy import deepcopy
from typing import Literal

from pydantic import Field

from ..planning_roles import PlanReviewFinding, PlanReviewOutput, _validate_target
from ..revision.assignment import required
from ..revision.verification import AssignmentResult
from ..roles import FullText, RoleOutput
from . import contains_prose
from .recheck import assignments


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
    """Only required work triggers revision, defines local edits and gets rechecked."""
    notes = qualified["findings"] if qualified else []
    general = [f for f in ordinary["findings"] if required(f)]
    focused = [f for f in notes if required(f)]
    combined = deepcopy(ordinary)
    combined["findings"] = general + focused
    if ordinary["decision"] == "accept" and focused:
        combined["decision"] = "revise"
        combined["decision_reason"] = " ".join(f["observation"] for f in focused)
    if combined["decision"] == "revise":
        # Full revisions can use the editor's suggestions. Final qualification notes stay archived.
        combined["findings"].extend(f for f in ordinary["findings"] if not required(f))
    PlanReviewOutput.model_validate(combined)
    return combined, assignments(ordinary=general, qualifications=focused)
