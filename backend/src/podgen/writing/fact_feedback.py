"""Fact finding contracts shared by original and revised assessments."""

from pydantic import Field

from .roles import EditorialFeedback, EditorialFinding, FullText


class FactFinding(EditorialFinding):
    support_labels: list[FullText] = Field(
        description="Exact supplied support labels needed for this finding and repair; empty if unsupported."
    )


class SourcedFactFinding(FactFinding):
    source_read_ids: list[FullText] = Field(
        description="Exact E identifiers returned by read_source in this review that support this specific finding. Empty when existing evidence suffices."
    )


class FactFeedback(EditorialFeedback):
    findings: list[FactFinding]
