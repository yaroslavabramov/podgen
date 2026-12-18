"""Explicit product fields for the library, progress, reading, listening and repair."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field, JsonValue

from .issues import Issue
from .views import Line


class Acceptance(BaseModel):
    reason: str
    accepted_at: datetime
    audio_sha256: str


class Episode(BaseModel):
    run_id: UUID
    revision: int
    status: str
    phase: str
    desired_state: str
    topic: str
    language: str
    format: str
    target_seconds: int
    created_at: datetime
    updated_at: datetime
    error_code: Issue | None
    acceptance: Acceptance | None
    verified_audio: bool
    show_id: UUID | None
    show_revision: int | None
    archived: bool
    command_id: UUID | None
    operation: str | None
    command_status: str | None
    command_error: Issue | None
    active: bool
    needs_attention: bool


class LocalEpisode(Episode):
    error_code: str | None
    command_error: str | None
    target_seconds: str
    acceptance: dict[str, JsonValue] | None


class Page(BaseModel):
    items: list[Episode]
    next_cursor: UUID | None


class LocalPage(Page):
    items: list[LocalEpisode]


class BudgetStop(BaseModel):
    stage: str
    stop_id: UUID
    can_continue: bool


class Shortfall(BaseModel):
    current_words: int
    minimum_words: int
    target_words: int


class Detail(Episode):
    shortfall: Shortfall | None
    budget_stop: BudgetStop | None
    command_candidate_ids: list[UUID] | None


class LocalDetail(LocalEpisode):
    shortfall: Shortfall | None
    budget_stop: dict[str, JsonValue] | None


class Command(BaseModel):
    command_id: UUID
    operation: str
    status: str
    error_code: Issue | None


class LocalCommand(Command):
    error_code: str | None


class Milestone(BaseModel):
    revision: int
    created_at: datetime
    milestone: str


class Duration(BaseModel):
    min_seconds: int
    max_seconds: int


class Act(BaseModel):
    title: str
    description: str
    duration: Duration | None


class Plan(BaseModel):
    question: str
    checked: bool
    acts: list[Act]
    ending: str | None
    duration: Duration | None
    hosts: list[str]


class Script(BaseModel):
    checked: bool
    utterances: list[Line]


class TimedUtterance(Line):
    utterance_id: str
    start_seconds: float | None


class Media(BaseModel):
    audio_sha256: str
    duration: float
    peaks: list[float]
    utterances: list[TimedUtterance]


class Source(BaseModel):
    title: str
    url: str
    domain: str
    status: str
    coverage: str | None


class Sources(BaseModel):
    sources: list[Source]


class ScriptSpan(BaseModel):
    utterance_id: str
    char_start: int
    char_end: int


class Passage(BaseModel):
    start_seconds: float
    end_seconds: float
    script_spans: list[ScriptSpan]


class Candidate(Passage):
    id: UUID
    route: str
    expected: str
    recognized: str


class TargetCheck(BaseModel):
    heard_as_written: bool


class Repair(Passage):
    target_check: TargetCheck | None
    context_seconds: float
    candidate_id: UUID
    text: str


class ListeningReview(BaseModel):
    candidates: list[Candidate]
    can_repair: bool
    matches_current_master: bool
    can_repair_new_takes: bool
    repairs: list[Repair]


class Findings(ListeningReview):
    revision: int
    max_repair_candidates: int = Field(
        ge=0,
        le=50,
        description=(
            "Policy limit per repair on this recording. Zero means no batch fits. "
            "Check permissions, master state and the current revision separately."
        ),
    )


class LocalFindings(ListeningReview):
    repairs: list[dict[str, JsonValue]]
    repair_master_id: UUID | None
    repair_master_sha256: str | None
