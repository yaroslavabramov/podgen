"""Operational research tools; editorial decisions remain in the existing role schema."""

from typing import Literal

from pydantic import Field

from podgen.writing.prompts.text import text as prompt_text
from podgen.writing.source_arguments import Arguments

REPORT_SELECTION_STAGES = frozenset(
    {"plan", "plan-revise", "plan-review", "plan-review-revised", "plan-review-polished"}
)
ROLE_TOOL_KEY = "role_tool_scope"
ROLE_TOOL_VERSION = "planning-report-selection/1"


class CatalogPage(Arguments):
    offset: int = Field(ge=0, description=prompt_text("research-tools", "CatalogPage.offset"))


class SourceCatalogPage(CatalogPage):
    version: str | None = Field(description=prompt_text("research-tools", "SourceCatalogPage.version"))


class ResearchCitationPage(SourceCatalogPage):
    result_id: str = Field(description=prompt_text("research-tools", "ResearchCitationPage.result_id"))


class SourceRequest(Arguments):
    source_id: str | None = Field(description=prompt_text("research-tools", "SourceRequest.source_id"))
    url: str | None = Field(description=prompt_text("research-tools", "SourceRequest.url"))
    reason: str


class ResearchRequest(Arguments):
    question: str
    reason: str


class ResearchAnchor(Arguments):
    utterance_index: int = Field(ge=0)
    quote: str = Field(
        min_length=1,
        description=prompt_text("research-tools", "ResearchAnchor.quote"),
    )


class AnchoredResearchRequest(ResearchRequest):
    anchors: list[ResearchAnchor] = Field(
        min_length=1,
        description=prompt_text("research-tools", "AnchoredResearchRequest.anchors"),
    )


class WorkingState(Arguments):
    state: str = Field(description=prompt_text("research-tools", "WorkingState.state"))
    resume_state: str = Field(description=prompt_text("research-tools", "WorkingState.resume_state"))
    receipt_ids: list[str]


class HistoryRead(Arguments):
    kind: Literal["tool_result", "conversation"]
    index: int = Field(ge=0)
    start: int = Field(ge=0)
    end: int | None


class ResearchRead(Arguments):
    result_id: str = Field(description=prompt_text("research-tools", "ResearchRead.result_id"))
    start: int = Field(ge=0)
    end: int | None


class ResearchSelection(Arguments):
    result_id: str = Field(description=prompt_text("research-tools", "ResearchSelection.result_id"))
    reason: str = Field(description=prompt_text("research-tools", "ResearchSelection.reason"))
