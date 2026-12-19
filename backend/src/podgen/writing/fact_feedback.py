"""Fact finding contracts shared by original and revised assessments."""

from pydantic import Field

from podgen.writing.prompts.text import text as prompt_text

from .roles import EditorialFeedback, EditorialFinding, FullText


class FactFinding(EditorialFinding):
    support_labels: list[FullText] = Field(description=prompt_text("roles", "FactFinding.support_labels"))


class SourcedFactFinding(FactFinding):
    source_read_ids: list[FullText] = Field(
        description=prompt_text("roles", "SourcedFactFinding.source_read_ids")
    )


class FactFeedback(EditorialFeedback):
    findings: list[FactFinding]
