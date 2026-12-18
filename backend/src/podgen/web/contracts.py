"""Public input contracts; unsupported options fail rather than being silently ignored."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import Field, field_validator, model_validator
from pydantic.json_schema import SkipJsonSchema

from .casting.contracts import CastInput
from .input_types import Input, Nonempty, Title

WritingLimit = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]{0,8})(\.[0-9]{1,6})?$")]
RetryLimit = Annotated[str, Field(pattern=r"^[0-9]{1,9}(\.[0-9]{1,6})?$")]


class ShowInput(Input):
    cast: CastInput | None = None
    name: Title
    description: str = Field(default="", max_length=2000)
    audience: Nonempty
    minutes: int = Field(default=30, ge=3, le=120)
    color: int = Field(default=0, ge=0, le=5)
    preset_id: str = Field(min_length=1, max_length=100)
    preset_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class ShowCreate(ShowInput):
    show_id: UUID = Field(default_factory=uuid4)


class ShowUpdate(ShowInput):
    expected_revision: int = Field(ge=1)


class EpisodeInput(Input):
    max_research_jobs: int | None = Field(default=None, ge=1, le=20, strict=True)
    writing_max_cost_usd: WritingLimit | None = None
    storyteller_id: Literal["host-1", "host-2"] | None = None
    run_id: UUID
    show_id: UUID
    show_revision: int = Field(ge=1)
    topic: Nonempty
    minutes: int = Field(ge=3, le=120)
    knowledge_cutoff: date

    @field_validator("writing_max_cost_usd")
    @classmethod
    def positive_writing_budget(cls, value):
        if value is not None and Decimal(value) <= 0:
            raise ValueError("Writing budget must be positive.")
        return value


class CommandInput(Input):
    command_id: UUID
    operation: Literal["run", "resume", "repair", "accept", "continue_budget"]
    expected_revision: int = Field(ge=0)
    reason: Nonempty = "Requested through the episode interface."
    candidate_ids: list[UUID] = Field(default_factory=list, max_length=50)
    max_total_usd: RetryLimit | None = None
    budget_stop_id: UUID | None = None
    accept_short_script: bool = Field(
        default=False,
        strict=True,
        exclude_if=lambda value: not value,
        description="Only for resume. Authorize recording the short script at expected_revision.",
    )


# Bind historical requests to their original hashes. Only exact replays can
# carry an old amount. New clients have no supplier prices in their contract.
class HostedEpisodeInput(EpisodeInput):
    writing_max_cost_usd: SkipJsonSchema[WritingLimit | None] = None


class HostedCommandInput(CommandInput):
    max_total_usd: SkipJsonSchema[RetryLimit | None] = None
    retry_repair: bool = Field(
        default=False,
        strict=True,
        description=(
            "Only for repair after a confirmed provider rejection. Use the same findings and "
            "an explicit reason to authorize one more delivery of the rejected step."
        ),
    )
    retry_recognition: bool = Field(
        default=False,
        strict=True,
        description=(
            "Only for resume after episode_audio_verification_provider_rejected. "
            "Supply an explicit reason and set true to consent to one more paid recognition "
            "of the saved audio. Submit the decision at the current episode revision."
        ),
    )

    @model_validator(mode="after")
    def retry_consent(self):
        if self.retry_repair and (self.operation != "repair" or "reason" not in self.model_fields_set):
            raise ValueError("A repair retry requires repair and an explicit reason.")
        if self.retry_recognition and (self.operation != "resume" or "reason" not in self.model_fields_set):
            raise ValueError("A recognition retry requires resume and an explicit reason.")
        return self


class ArchiveInput(Input):
    archived: bool


DEFERRED = [
    {
        "name": "Plan and script approval",
        "reason": "General approval is unavailable. A short reviewed script requires recording consent.",
    },
    {
        "name": "Materials and supplied-only research",
        "reason": "Uploads are not connected to episode preparation.",
    },
    {
        "name": "Style, editorial rules and pronunciation",
        "reason": "No versioned show-level runtime binding yet.",
    },
    {"name": "Strict duration", "reason": "Duration is a target; the runtime cannot guarantee exact length."},
    {
        "name": "Free-form edits and undo",
        "reason": "Only confirmed recognition findings support local audio repair.",
    },
    {
        "name": "Accounts, teams and notifications",
        "reason": "This installation uses a configured local operator.",
    },
    {"name": "Private links and publishing", "reason": "No public release or sharing service."},
    {
        "name": "Chapter navigation",
        "reason": "Story acts are not yet linked to recording timestamps. Timed passages are available.",
    },
    {
        "name": "Source passages and citations",
        "reason": "Sources are saved, but links from each script passage to its evidence are not displayed yet.",
    },
    {
        "name": "MP3, captions, chapters and show notes",
        "reason": "The accepted package currently contains WAV, script and acceptance.",
    },
]
