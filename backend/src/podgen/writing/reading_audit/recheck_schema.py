"""Delta wire reports expand into the existing complete, evidence-bound fact audit."""

from typing import Literal

from pydantic import Field, field_validator

from podgen.writing.prompts.text import text as prompt_text

from ..roles import FullText, RoleOutput
from .schemas import AuditedFact, DecisionDisposition


class RetainedConfirmation(RoleOutput):
    confirmed: Literal[True] = Field(
        description=prompt_text("reading-recheck", "RetainedConfirmation.confirmed")
    )
    grounds: FullText = Field(description=prompt_text("reading-recheck", "RetainedConfirmation.grounds"))

    @field_validator("confirmed", mode="before")
    @classmethod
    def explicit_boolean_confirmation(cls, value):
        if value is not True:
            raise ValueError("audit_delta_confirmation_missing")
        return value


class ChangedDecision(DecisionDisposition):
    disposition: Literal["reassessed", "retired"]


class FactRecheck(AuditedFact):
    retained_confirmation: RetainedConfirmation
    previous_dispositions: list[ChangedDecision]
