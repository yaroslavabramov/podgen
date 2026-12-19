"""Both editors explicitly choose repair scale and address dependent passages."""

from typing import Literal

from pydantic import Field, model_validator

from podgen.writing.fact_feedback import FactFeedback, SourcedFactFinding
from podgen.writing.prompts.text import text as prompt_text
from podgen.writing.reader_feedback import ReaderFeedback, RevisionScope, check_scope
from podgen.writing.roles import FullText, RoleOutput, UtteranceAnchor


class DependentPassage(RoleOutput):
    reason: FullText = Field(description=prompt_text("reading-audit", "DependentPassage.reason"))
    anchors: list[UtteranceAnchor] = Field(min_length=1)


class RevisionAssessment(RevisionScope):
    scale: Literal["none", "local", "sequence", "whole_episode"] = Field(
        description=prompt_text("reading-audit", "RevisionAssessment.scale")
    )
    dependent_passages: list[DependentPassage] = Field(
        description=prompt_text("reading-audit", "RevisionAssessment.dependent_passages")
    )


class ReaderAssessment(ReaderFeedback):
    revision_scope: RevisionAssessment

    def anchored_groups(self):
        return {
            **super().anchored_groups(),
            "dependent_passages": self.revision_scope.dependent_passages,
        }


class FactAssessment(FactFeedback):
    revision_scope: RevisionAssessment

    @model_validator(mode="after")
    def consistent_scope(self):
        return check_scope(self)

    def anchored_groups(self):
        return {
            **super().anchored_groups(),
            "revision_scope": [self.revision_scope],
            "dependent_passages": self.revision_scope.dependent_passages,
        }


class SequenceRange(RoleOutput):
    anchors: list[UtteranceAnchor] = Field(
        min_length=2,
        max_length=2,
        description=prompt_text("reading-audit", "SequenceRange.anchors"),
    )
    reason: FullText


class PinpointAssessment(RevisionAssessment):
    scale: Literal["none", "local", "whole_episode"] = Field(
        description=prompt_text("reading-audit", "PinpointAssessment.scale")
    )


class SequenceAssessment(RevisionAssessment):
    scale: Literal["sequence"]
    sequence_ranges: list[SequenceRange] = Field(
        min_length=1,
        description=prompt_text("reading-audit", "SequenceAssessment.sequence_ranges"),
    )


class ReaderAssessmentV4(ReaderAssessment):
    revision_scope: PinpointAssessment | SequenceAssessment

    def anchored_groups(self):
        return {
            **super().anchored_groups(),
            "sequence_ranges": getattr(self.revision_scope, "sequence_ranges", []),
        }


class FactAssessmentV2(FactAssessment):
    revision_scope: PinpointAssessment | SequenceAssessment

    def anchored_groups(self):
        return {
            **super().anchored_groups(),
            "sequence_ranges": getattr(self.revision_scope, "sequence_ranges", []),
        }


class SourcedFactAssessment(FactAssessmentV2):
    findings: list[SourcedFactFinding]


def select_mode(readings):
    scales = [row["revision_scope"]["scale"] for row in readings.values()]
    if any(scale in ("sequence", "whole_episode") for scale in scales):
        if "whole_episode" in scales:
            return "structural"
        if all(
            "sequence_ranges" in row["revision_scope"]
            for row in readings.values()
            if row["revision_scope"]["scale"] == "sequence"
        ):
            return "sequence"
        return "structural"
    if "local" in scales:
        return "targeted"
    raise ValueError("revision_requires_explicit_scope")
