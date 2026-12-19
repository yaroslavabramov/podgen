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
    previous_dispositions: list[ChangedDecision] = Field(
        description=prompt_text("reading-recheck", "FactRecheck.previous_dispositions")
    )


def schema():
    from .consistency import describe
    from .descriptions import DEFINITIONS, describe_fact

    result = FactRecheck.model_json_schema()
    describe_fact(result)
    for key, description in DEFINITIONS["DecisionDisposition"].items():
        result["$defs"]["ChangedDecision"]["properties"][key]["description"] = description
    describe(result)
    result["properties"]["previous_dispositions"]["description"] = prompt_text(
        "reading-recheck", "previous_dispositions"
    )
    result["$defs"]["ChangedDecision"]["properties"]["disposition"]["description"] = prompt_text(
        "reading-recheck", "ChangedDecision.disposition"
    )
    result["$defs"]["FactAudit"]["properties"]["claim_checks"]["description"] = prompt_text(
        "reading-recheck", "FactAudit.claim_checks"
    )
    result["$defs"]["FactAudit"]["description"] = prompt_text("reading-recheck", "FactAudit")
    result["properties"]["finding_links"]["description"] += prompt_text(
        "reading-recheck", "finding_links.recheck_addendum"
    )
    return result
