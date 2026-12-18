from typing import Annotated, Literal
from uuid import UUID

from pydantic import Discriminator, Field, JsonValue, Tag, field_validator, model_validator

from podgen.domain.contracts.common import ArtifactRef, Contract, Text


class GeminiProfile(Contract):
    provider: Literal["gemini"] = "gemini"
    agent: Literal["deep-research-preview-04-2026", "deep-research-max-preview-04-2026"]
    api_revision: Literal["2026-05-20"] = "2026-05-20"
    credential_env: Text = "GEMINI_API_KEY"
    request_timeout_seconds: float = Field(default=120, ge=1, le=600)


EXA_AGENT = "exa-agent-low/1"


class ExaProfile(Contract):
    provider: Literal["exa"] = "exa"
    version: Literal["exa-agent-low/1"] = EXA_AGENT
    credential_env: Literal["EXA_API_KEY"] = "EXA_API_KEY"
    request_timeout_seconds: float = Field(default=135, ge=1, le=600)


LINE_SYNTHESIS = "line-synthesis/1"
LINE_QUOTATIONS = "line-research/1"


def is_line_request(request):
    return request.get("kind") in (LINE_QUOTATIONS, LINE_SYNTHESIS)


class LineResearchProfile(Contract):
    """A focused line investigated by a project model with web search and the run's source reader."""

    provider: Literal["line-research"] = "line-research"
    version: Literal["line-research/1", "line-synthesis/1"] = LINE_QUOTATIONS
    model: Text = "gpt-6.1-terra"
    reasoning_effort: Literal["low", "medium", "high"] = "medium"
    search_context_size: Literal["low", "medium", "high"] = "low"
    credential_env: Text = "OPENAI_API_KEY"
    max_passes: int = Field(default=3, ge=1, le=5)
    max_turns_per_pass: int = Field(default=12, ge=2, le=40)
    min_new_findings: int = Field(default=3, ge=1, le=20)
    max_usd: float = Field(default=1.5, gt=0, le=10)
    window_chars: int = Field(default=12000, ge=2000, le=40000)
    max_output_tokens: int = Field(default=24000, ge=2000, le=64000)
    request_timeout_seconds: float = Field(default=600, ge=1, le=1800)

    @field_validator("model")
    @classmethod
    def _priced(cls, value):
        from podgen.domain.cost_budget import RATES

        if RATES.get(value, {}).get("provider") != "openai" or "web_search_call" not in RATES[value]:
            raise ValueError("line_research_requires_priced_openai_search_model")
        return value


def _provider(value):
    # Commissions saved before line research carry Gemini profiles without a provider field.
    return value.get("provider", "gemini") if isinstance(value, dict) else value.provider


class ResearchConfig(Contract):
    contract: Literal["hosted-research/1"] = "hosted-research/1"
    run_id: UUID
    # Preserve the complete commission, including provider-independent editorial metadata.
    assignment: dict[str, JsonValue]
    instructions: Text
    profile: Annotated[
        Annotated[GeminiProfile, Tag("gemini")]
        | Annotated[LineResearchProfile, Tag("line-research")]
        | Annotated[ExaProfile, Tag("exa")],
        Discriminator(_provider),
    ]
    episode_spec_ref: ArtifactRef | None = None

    @model_validator(mode="after")
    def valid_assignment(self):
        for name in ("user_request", "output_language"):
            if not isinstance(self.assignment.get(name), str) or not self.assignment[name].strip():
                raise ValueError("hosted_research_assignment_requires_" + name)
        scope = self.assignment.get("scope")
        if not isinstance(scope, dict) or scope.get("source_mode") != "open_web":
            raise ValueError("hosted_research_requires_explicit_open_web_scope")
        if (
            isinstance(self.profile, (LineResearchProfile, ExaProfile))
            and self.profile.version in (LINE_SYNTHESIS, EXA_AGENT)
            and "script_context" in self.assignment
        ):
            raise ValueError("script_question_requires_quotation_profile")
        return self


class Approval(Contract):
    request_hash: Text
    reason: Text
    # The provider determines work performed within one job. This is not a USD cap.
    accepts_variable_provider_cost: Literal[True]


TERMINAL_STATUSES = {
    "completed",
    "failed",
    "cancelled",
    "incomplete",
    "requires_action",
    "requires_continuation",
}
