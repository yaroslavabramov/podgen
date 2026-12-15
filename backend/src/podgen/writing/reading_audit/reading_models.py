"""Typed judgments about edits to a previous script."""

from typing import Literal

from pydantic import Field, model_validator

from podgen.writing.reading_audit.scopes import ReaderAssessmentV4
from podgen.writing.roles import FullText, RoleOutput


class AssignmentResult(RoleOutput):
    assignment_id: FullText
    outcome: Literal["achieved", "solved_differently", "no_longer_needed", "still_open"]
    judgment: FullText = Field(description="What the edit actually did here and how that reads now.")
    followup_finding: int | None = Field(
        ge=0, description="Zero-based current finding for an outstanding issue; otherwise null."
    )


class RevisionReading(ReaderAssessmentV4):
    reading_mode: Literal["informed"]
    assignment_results: list[AssignmentResult]
    effect_on_episode: FullText = Field(
        description="How the edit changed the complete listening experience, including any loss worth repairing."
    )

    def verify_assignments(self, comparison):
        expected = [row["id"] for row in comparison["assignments"]]
        actual = [row.assignment_id for row in self.assignment_results]
        if sorted(actual) != sorted(expected):
            raise ValueError("revision_verification_assignments_mismatch")
        for row in self.assignment_results:
            index = row.followup_finding
            if (row.outcome == "still_open") != (index is not None) or (
                index is not None and index >= len(self.findings)
            ):
                raise ValueError("revision_verification_followup_mismatch")


class RequiredRevisionReading(RevisionReading):
    """/2 assignments are required work; an open task cannot be optional polish."""

    @model_validator(mode="after")
    def consistent_required_tasks(self):
        for row in self.assignment_results:
            if row.outcome != "still_open":
                continue
            index = row.followup_finding
            if index is None or index >= len(self.findings):
                raise ValueError("revision_verification_followup_mismatch")
            if self.recommendation == "keep":
                raise ValueError("revision_verification_keep_has_open_task")
            if self.findings[index].priority not in ("important", "blocking"):
                raise ValueError("revision_verification_open_task_requires_required_finding")
        return self
