"""Model-facing contracts for baseline A: draft, independent review, full revision.

The caller pins and archives the actual instructions, full inputs and outputs.
It schedules review in a separate invocation, enforces source access and any
blind-reading phases, and binds these wire outputs to canonical artifacts.
These models do not grant factual, editorial or audio acceptance.
"""

from typing import Annotated, Literal

from pydantic import Field

from podgen.domain.role_output import FullText as FullText
from podgen.domain.role_output import RoleOutput as RoleOutput
from podgen.writing.prompts.text import text as prompt_text

from .prompts import role_instructions as role_instructions

WritingStage = Literal["draft", "review", "revise"]
WritingFormat = Literal["solo", "dialogue"]


class WriteUtterance(RoleOutput):
    speaker: FullText = Field(description=prompt_text("roles", "WriteUtterance.speaker"))
    text: FullText = Field(description=prompt_text("roles", "WriteUtterance.text"))


class WriteOutput(RoleOutput):
    """One complete episode in playback order, never a summary or a patch."""

    utterances: list[WriteUtterance] = Field(min_length=1)


class UtteranceAnchor(RoleOutput):
    utterance_index: Annotated[int, Field(ge=0)] = Field(
        description=prompt_text("roles", "UtteranceAnchor.utterance_index")
    )
    quote: FullText = Field(description=prompt_text("roles", "UtteranceAnchor.quote"))


class EditorialStrength(RoleOutput):
    anchors: list[UtteranceAnchor] = Field(min_length=1)
    reason: FullText = Field(description=prompt_text("roles", "EditorialStrength.reason"))


class EditorialFinding(RoleOutput):
    dimension: Literal[
        "promise",
        "mechanism",
        "structure",
        "transition",
        "repetition",
        "oral_style",
        "speaker_contribution",
        "factuality",
        "attribution",
        "duration",
        "ending",
    ]
    priority: Literal["blocking", "important", "optional"]
    anchors: list[UtteranceAnchor] = Field(min_length=1)
    observation: FullText = Field(description=prompt_text("roles", "EditorialFinding.observation"))
    requested_change: FullText = Field(description=prompt_text("roles", "EditorialFinding.requested_change"))
    preserve: list[FullText] = Field(description=prompt_text("roles", "EditorialFinding.preserve"))


class ResearchNeed(RoleOutput):
    anchors: list[UtteranceAnchor] = Field(min_length=1)
    question: FullText
    why_needed: FullText


class EditorialFeedback(RoleOutput):
    """Actionable text review, not a fact-check report or evidence of human listening."""

    reading_mode: Literal["script_only", "informed"] = Field(
        description=prompt_text("roles", "EditorialFeedback.reading_mode")
    )
    listener_answer: FullText = Field(description=prompt_text("roles", "EditorialFeedback.listener_answer"))
    important_limits: list[FullText]
    strengths: list[EditorialStrength]
    findings: list[EditorialFinding]
    research_requests: list[ResearchNeed]
    duration_note: FullText = Field(description=prompt_text("roles", "EditorialFeedback.duration_note"))
    recommendation: Literal["keep", "revise", "needs_material"]

    def anchored_groups(self):
        return {name: getattr(self, name) for name in ("strengths", "findings", "research_requests")}

    def validate_against(self, script: WriteOutput) -> None:
        """Check wire anchors against the exact input before passing feedback on.

        This proves location/quote identity, not the reviewer's interpretation.
        Indexes cannot be reused automatically after revision or reordering.
        """
        for entry in (entry for rows in self.anchored_groups().values() for entry in rows):
            for anchor in entry.anchors:
                if anchor.utterance_index >= len(script.utterances):
                    raise ValueError("feedback_utterance_index_out_of_range")
                if anchor.quote not in script.utterances[anchor.utterance_index].text:
                    raise ValueError("feedback_quote_mismatch")
