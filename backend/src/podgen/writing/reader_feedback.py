"""An explicit editorial choice of repair scale, never inferred from text statistics."""

from typing import Literal

from pydantic import Field, model_validator

from podgen.writing.prompts.text import text as prompt_text

from .roles import EditorialFeedback, FullText, RoleOutput, UtteranceAnchor


def check_scope(feedback):
    if feedback.recommendation == "keep" and (
        feedback.revision_scope.scale != "none"
        or any(f.priority in ("blocking", "important") for f in feedback.findings)
    ):
        raise ValueError("keep_cannot_require_revision")
    if feedback.recommendation == "revise" and feedback.revision_scope.scale == "none":
        raise ValueError("revise_requires_revision_scope")
    return feedback


class RevisionScope(RoleOutput):
    """Choose the scale from the complete text. Keep means no required repair; local praise does not settle the scale."""

    scale: Literal["none", "local", "sequence", "whole_episode"] = Field(
        description=prompt_text("roles", "RevisionScope.scale")
    )
    reason: FullText = Field(description=prompt_text("roles", "RevisionScope.reason"))
    anchors: list[UtteranceAnchor] = Field(description=prompt_text("roles", "RevisionScope.anchors"))

    @model_validator(mode="after")
    def addressed_repair(self):
        if self.scale != "none" and not self.anchors:
            raise ValueError("revision_scope_requires_anchor")
        return self


class ReaderFeedback(EditorialFeedback):
    revision_scope: RevisionScope

    @model_validator(mode="after")
    def consistent_scope(self):
        return check_scope(self)

    def anchored_groups(self):
        return {**super().anchored_groups(), "revision_scope": [self.revision_scope]}
