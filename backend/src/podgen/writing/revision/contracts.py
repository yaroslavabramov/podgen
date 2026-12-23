"""Private model outputs expand to the unchanged public WriteOutput contract."""

from typing import Literal

from pydantic import ConfigDict, Field

from podgen.writing.prompts.text import text as prompt_text

from ..roles import FullText, RoleOutput, WriteUtterance

VERSION = "addressed-script-revision/1"


def response_mode(operation):
    """Dialogue document edits use the same pinned version reply as solo structural edits."""
    mode = operation["mode"]
    return "structural" if mode == "document" else mode


class Composition(RoleOutput):
    model_config = ConfigDict(json_schema_extra={"description": prompt_text("revision", "Composition")})

    main_question: FullText
    listener_promise: FullText
    route_summary: FullText
    decisions: list[FullText] = Field(description=prompt_text("revision", "Composition.decisions"))


class OpenResearchQuestion(RoleOutput):
    question: FullText
    why_needed: FullText


class CompositionState(Composition):
    unresolved_questions: list[OpenResearchQuestion] = Field(default_factory=list)


class ReplaceText(RoleOutput):
    operation: Literal["replace"]
    target_id: FullText
    text: FullText = Field(description=prompt_text("revision", "ReplaceText.text"))


class DeleteText(RoleOutput):
    operation: Literal["delete"]
    target_id: FullText


class InsertUtterances(RoleOutput):
    operation: Literal["insert"]
    target_id: FullText
    utterances: list[WriteUtterance] = Field(min_length=1)


class TargetedRevision(RoleOutput):
    edits: list[ReplaceText | DeleteText | InsertUtterances] = Field(min_length=1)
    composition_update: Composition | None


class StructuralRevision(RoleOutput):
    version: int = Field(ge=0, description=prompt_text("revision", "version"))
    composition_update: Composition | None


class SequenceEdit(RoleOutput):
    range_id: FullText
    utterances: list[WriteUtterance]


class SequenceRevision(RoleOutput):
    sequences: list[SequenceEdit] = Field(min_length=1)
    edits: list[ReplaceText | DeleteText | InsertUtterances]
    composition: Composition
