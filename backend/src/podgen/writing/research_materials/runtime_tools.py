"""Operational research tools; editorial decisions remain in the existing role schema."""

from typing import Literal

from pydantic import Field

from podgen.writing.source_tools.contracts import Arguments

REPORT_SELECTION_STAGES = frozenset(
    {"plan", "plan-revise", "plan-review", "plan-review-revised", "plan-review-polished"}
)
ROLE_TOOL_KEY = "role_tool_scope"
ROLE_TOOL_VERSION = "planning-report-selection/1"


class CatalogPage(Arguments):
    offset: int = Field(ge=0, description="Start at zero, then use next_offset.")


class SourceCatalogPage(CatalogPage):
    version: str | None = Field(
        description="Null on the first page; reuse returned catalog_version for continuation."
    )


class ResearchCitationPage(SourceCatalogPage):
    result_id: str = Field(
        description="X report identifier whose local citation numbers must be mapped to retained S documents."
    )


class SourceRequest(Arguments):
    source_id: str | None = Field(
        description="Known S identifier, or null when supplying a new URL. Supply exactly one of source_id and url."
    )
    url: str | None = Field(
        description="Exact new URL, or null when using source_id. Known S references avoid copying long redirect URLs."
    )
    reason: str


class ResearchRequest(Arguments):
    question: str
    reason: str


class ResearchAnchor(Arguments):
    utterance_index: int = Field(ge=0)
    quote: str = Field(
        min_length=1,
        description="Exact substring of the indexed original utterance; preserve case and punctuation.",
    )


class AnchoredResearchRequest(ResearchRequest):
    anchors: list[ResearchAnchor] = Field(
        min_length=1,
        description="Exact anchors from the script under factual assessment. The runtime supplies full original turns and their neighbors.",
    )


class WorkingState(Arguments):
    state: str = Field(
        description="Complete durable working result, progress, coverage, unresolved issues and next actions. No editorial verdict is required. This full text replaces no persisted evidence."
    )
    resume_state: str = Field(
        description="Separately authored compact continuation state, with exact pointers to full working notes and evidence. Full state is persisted without truncation; only this compact field enters the next model window."
    )
    receipt_ids: list[str]


class HistoryRead(Arguments):
    kind: Literal["tool_result", "conversation"]
    index: int = Field(ge=0)
    start: int = Field(ge=0)
    end: int | None


class ResearchRead(Arguments):
    result_id: str = Field(
        description="X identifier returned by request_research; synthesis, never primary evidence."
    )
    start: int = Field(ge=0)
    end: int | None


class ResearchSelection(Arguments):
    result_id: str = Field(
        description="X identifier of the full supplemental report selected for this plan's author."
    )
    reason: str = Field(description="Why the accepted plan's author needs this complete supplemental report.")
