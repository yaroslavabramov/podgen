from decimal import Decimal
from typing import Annotated, Literal
from uuid import uuid5

from pydantic import AfterValidator, Field, StringConstraints, model_validator

from podgen.domain.contracts.common import UUID, ArtifactRef, Contract, PositiveInt, RuntimeRef
from podgen.domain.errors import RunFailure as RunFailure
from podgen.writing.recording import RecordingSpec


def run_manifest_ref(run_id: UUID) -> RuntimeRef:
    return RuntimeRef(record_kind="context_assembly", record_id=uuid5(run_id, "manifest"))


def _positive_writing_cost(value):
    if Decimal(value) <= 0:
        raise ValueError("episode_writing_budget_must_be_positive")
    return value


WritingCostUSD = Annotated[
    str,
    StringConstraints(pattern=r"^(0|[1-9][0-9]{0,8})(\.[0-9]{1,6})?$"),
    AfterValidator(_positive_writing_cost),
]


class RunLimits(Contract):
    max_total_input_tokens: PositiveInt = 4194304
    max_total_output_tokens: PositiveInt = 393216
    max_elapsed_seconds: PositiveInt = 14400


class WritingRunCommand(Contract):
    run_id: UUID
    project_id: UUID
    actor_id: UUID
    case_id: str = Field(min_length=1)
    fixed_plan_input_ref: RuntimeRef | None = None
    author_ref: RuntimeRef
    writer_profile_ref: ArtifactRef
    reviewer_profile_ref: ArtifactRef
    plan_mode: Literal["fixed-plan", "own-plan"] = "fixed-plan"
    planner_profile_ref: ArtifactRef | None = None
    plan_reviewer_profile_ref: ArtifactRef | None = None
    max_plan_revisions: Literal[0, 1] = 1
    max_script_revisions: Literal[0, 1, 2] = 2
    initial_script_ref: RuntimeRef | None = None
    material_parent_run_id: UUID | None = None
    episode_editorial_policy: Literal["episode-editorial/1"] | None = None
    initial_writing_cost_usd: WritingCostUSD | None = None
    limits: RunLimits = Field(default_factory=RunLimits)
    # A dialogue draft recorded as a conversation of the show hosts instead of written by the author.
    recording: RecordingSpec | None = None

    @model_validator(mode="before")
    @classmethod
    def restore_or_infer_workflow(cls, value):
        # An omitted mode in archived fixed-plan commands has no planning profiles.
        # A new programmatic request supplying both planners can select own-plan unambiguously.
        if (
            isinstance(value, dict)
            and "plan_mode" not in value
            and value.get("planner_profile_ref") is not None
            and value.get("plan_reviewer_profile_ref") is not None
            and value.get("fixed_plan_input_ref") is None
            and value.get("initial_script_ref") is None
        ):
            value = {**value, "plan_mode": "own-plan"}
        return value

    @model_validator(mode="after")
    def planning_profiles(self):
        if self.initial_writing_cost_usd is not None and (
            self.episode_editorial_policy is None or self.material_parent_run_id is not None
        ):
            raise ValueError("initial_writing_cost_requires_new_episode")
        if self.recording is not None and self.initial_script_ref is not None:
            raise ValueError("recording_requires_a_new_draft")
        if self.material_parent_run_id is not None and (
            self.material_parent_run_id == self.run_id
            or self.plan_mode != "fixed-plan"
            or self.fixed_plan_input_ref is None
        ):
            raise ValueError("material_continuation_requires_saved_fixed_plan")
        if self.plan_mode == "own-plan" and self.fixed_plan_input_ref is not None:
            raise ValueError("own_plan_forbids_fixed_input")
        if self.plan_mode == "own-plan" and (
            self.planner_profile_ref is None or self.plan_reviewer_profile_ref is None
        ):
            raise ValueError("own_plan_requires_explicit_profiles")
        if self.plan_mode == "fixed-plan" and (
            self.planner_profile_ref is not None or self.plan_reviewer_profile_ref is not None
        ):
            raise ValueError("planning_profiles_require_own_plan")
        if self.initial_script_ref is not None and self.plan_mode == "own-plan":
            raise ValueError("initial_script_does_not_require_new_plan")
        return self


def command_payload(command):
    """Keep fingerprints of pre-policy strict commands stable."""
    payload = command.model_dump(mode="json")
    if command.episode_editorial_policy is None:
        payload.pop("episode_editorial_policy")
    if command.initial_writing_cost_usd is None:
        payload.pop("initial_writing_cost_usd")
    if command.recording is None:
        payload.pop("recording")
    if command.material_parent_run_id is None:
        payload.pop("material_parent_run_id")
    if command.plan_mode == "fixed-plan":
        for field in ("plan_mode", "planner_profile_ref", "plan_reviewer_profile_ref", "max_plan_revisions"):
            payload.pop(field)
    return payload
