"""Explicit operator ceilings and the customer-visible credit contract."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, Field, StringConstraints

from ..input_types import Input

Operation = Literal["run", "resume", "continue_budget", "repair", "preview"]
PaidAction = Literal[
    "model_submit",
    "hosted_research_submit",
    "exa_contents",
    "line_research_submit",
    "audio_submit",
    "audio_recognition",
    "audio_replacement",
    "audio_localization",
]
Credits = Annotated[int, Field(strict=True, ge=1, le=10**9)]
DispatchLimit = Annotated[int, Field(strict=True, ge=1, le=100000)]


def _positive(value):
    if Decimal(value) <= 0:
        raise ValueError("funding_limit_must_be_positive")
    return value


USD = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]{0,5})(\.[0-9]{1,9})?$"), AfterValidator(_positive)]


class Tariff(Input):
    version: Annotated[str, StringConstraints(min_length=1, max_length=100, strip_whitespace=True)]
    episode_credits_per_minute: Credits
    preview_credits: Credits
    repair_credits_per_candidate: Credits


class Limits(Input):
    max_minutes: int = Field(strict=True, ge=3, le=120)
    max_research_jobs: int = Field(strict=True, ge=1, le=20)
    max_writing_total_usd: USD
    max_audio_usd: USD
    max_verification_usd: USD
    max_preview_usd: USD
    max_repair_candidates: int = Field(strict=True, ge=1, le=50)
    max_repair_usd: USD
    max_commands_per_workspace_day: DispatchLimit
    max_dispatches: dict[PaidAction, DispatchLimit]


class FundingPolicy(Input):
    tariff: Tariff
    limits: Limits
    # An explicit exposure allowance per request. These are not supplier price guarantees.
    variable_costs: dict[PaidAction, USD] = Field(default_factory=dict)


class Quote(Input):
    operation: Operation
    quote_hash: str
    tariff_version: str
    units: int
    unit_credits: int
    total_credits: int
    already_held_credits: int
    additional_hold_credits: int
    available_credits: int


class CreditEntry(Input):
    sequence: int
    operation_id: UUID
    kind: Literal["credit", "debit", "refund", "hold", "capture", "release"]
    balance_delta: int
    held_delta: int
    created_at: datetime


class Balance(Input):
    total_credits: int
    held_credits: int
    available_credits: int
    entries: list[CreditEntry]
    next_before: int | None


class FundingDenied(Exception):
    """Worker dispatch was refused. Captured receipts remain writable."""

    def __init__(self, code="funding_denied"):
        self.code = code
        super().__init__(code)
