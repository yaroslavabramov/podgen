"""Fact finding contracts shared by original and revised assessments."""

from .roles import EditorialFeedback, EditorialFinding, FullText


class FactFinding(EditorialFinding):
    support_labels: list[FullText]


class SourcedFactFinding(FactFinding):
    source_read_ids: list[FullText]


class FactFeedback(EditorialFeedback):
    findings: list[FactFinding]
