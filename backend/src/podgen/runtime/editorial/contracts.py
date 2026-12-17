from decimal import Decimal
from typing import Annotated, Literal
from uuid import uuid5

from pydantic import AfterValidator, Field, StringConstraints, field_validator, model_validator

from podgen.domain.contracts.common import UUID, ArtifactRef, Contract, PositiveInt, RuntimeRef
from podgen.domain.errors import RunFailure as RunFailure
from podgen.writing.behavior import CANDIDATES, NARRATIVES, PRODUCTION, ProfileName
from podgen.writing.recording import RecordingSpec


def run_manifest_ref(run_id: UUID) -> RuntimeRef:
    return RuntimeRef(record_kind="context_assembly", record_id=uuid5(run_id, "manifest"))


Stage = Literal[
    "draft",
    "review",
    "revise",
    "plan",
    "plan-review",
    "plan-revise",
    "plan-review-revised",
    "plan-qualifications",
    "plan-judgment",
    "plan-qualifications-revised",
    "plan-judgment-revised",
    "plan-polish",
    "plan-review-polished",
    "plan-qualifications-polished",
    "plan-judgment-polished",
    "reader-review",
    "fact-review",
    "reader-review-1",
    "fact-review-1",
    "reader-review-2",
    "fact-review-2",
    "reader-review-3",
    "fact-review-3",
    "revise-1",
    "revise-2",
    "revise-3",
]
STAGES = ("draft", "review", "revise")
PLANNING_STAGES = ("plan", "plan-review", "plan-revise", "plan-review-revised")
ALL_STAGES = (*PLANNING_STAGES, *STAGES)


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
    max_total_input_tokens: PositiveInt = 196608
    max_total_output_tokens: PositiveInt = 131072
    max_elapsed_seconds: PositiveInt = 7200


class WritingRunCommand(Contract):
    run_id: UUID
    project_id: UUID
    actor_id: UUID
    case_id: str = Field(min_length=1)
    input_contract: Literal["editorial-role-packets/1", "legacy-author-materials/1"] = (
        "editorial-role-packets/1"
    )
    fixed_plan_input_ref: RuntimeRef | None = None
    author_ref: RuntimeRef
    writer_profile_ref: ArtifactRef
    reviewer_profile_ref: ArtifactRef
    plan_mode: Literal["fixed-plan", "own-plan"] = "fixed-plan"
    planner_profile_ref: ArtifactRef | None = None
    plan_reviewer_profile_ref: ArtifactRef | None = None
    max_plan_revisions: Literal[0, 1] = 1
    review_mode: Literal["informed-v1", "independent-readings/1"] = "independent-readings/1"
    max_script_revisions: Literal[0, 1, 2] = 2
    behavior_profile: ProfileName | None = None
    editorial_pass: Literal[1, 2, 3] = 1
    initial_script_ref: RuntimeRef | None = None
    planning_parent_run_id: UUID | None = None
    planning_continuation_limit: PositiveInt | None = None
    editorial_parent_run_id: UUID | None = None
    material_parent_run_id: UUID | None = None
    editorial_additional_input_tokens: int | None = Field(default=None, ge=0)
    editorial_additional_output_tokens: int | None = Field(default=None, ge=0)
    editorial_terminal_cut: bool = False
    plan_editorial_policy: Literal["plan-editorial/1", "plan-editorial/2"] | None = None
    episode_editorial_policy: Literal["episode-editorial/1"] | None = None
    initial_writing_cost_usd: WritingCostUSD | None = None
    repeat_index: int = Field(default=0, ge=0)
    review_anchor_policy: Literal["strict", "bounded-selection-v1"] = "strict"
    limits: RunLimits = Field(default_factory=RunLimits)
    # A dialogue draft recorded as a conversation of the show hosts instead of written by the author.
    recording: RecordingSpec | None = None

    @model_validator(mode="before")
    @classmethod
    def restore_or_infer_workflow(cls, value):
        if (
            isinstance(value, dict)
            and value.get("input_contract") == "legacy-author-materials/1"
            and "review_mode" not in value
        ):
            value = {**value, "review_mode": "informed-v1"}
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

    @field_validator("author_ref", mode="before")
    @classmethod
    def restore_staging_selector(cls, value):
        if isinstance(value, dict) and value.get("selector") == "staged-author":
            if set(value) != {"selector", "record_id"}:
                raise ValueError("invalid_staged_author_selector")
            return RuntimeRef(record_kind="user_input", record_id=value["record_id"])
        return value

    @model_validator(mode="after")
    def planning_profiles(self):
        if self.plan_editorial_policy and (
            self.plan_mode != "own-plan" or self.input_contract != "editorial-role-packets/1"
        ):
            raise ValueError("plan_editorial_policy_requires_own_editorial_plan")
        if self.episode_editorial_policy is not None and (
            self.input_contract != "editorial-role-packets/1"
            or self.review_mode != "independent-readings/1"
            or self.editorial_parent_run_id is not None
            or self.planning_parent_run_id is not None
            or self.behavior_profile not in (None, PRODUCTION)
        ):
            raise ValueError("invalid_episode_editorial_policy")
        if self.initial_writing_cost_usd is not None and (
            self.episode_editorial_policy is None or self.material_parent_run_id is not None
        ):
            raise ValueError("initial_writing_cost_requires_new_episode")
        if self.recording is not None and (
            self.input_contract != "editorial-role-packets/1"
            or self.review_mode != "independent-readings/1"
            or self.initial_script_ref is not None
            or self.editorial_parent_run_id is not None
        ):
            raise ValueError("recording_requires_editorial_inputs_and_independent_readings")
        if self.material_parent_run_id is not None and (
            self.material_parent_run_id == self.run_id
            or self.plan_mode != "fixed-plan"
            or self.fixed_plan_input_ref is None
            or self.editorial_parent_run_id is not None
            or self.planning_parent_run_id is not None
            or self.input_contract != "editorial-role-packets/1"
        ):
            raise ValueError("material_continuation_requires_saved_fixed_plan")
        if self.editorial_parent_run_id is None:
            if (
                self.editorial_additional_input_tokens is not None
                or self.editorial_additional_output_tokens is not None
                or self.editorial_terminal_cut
            ):
                raise ValueError("editorial_continuation_required")
        elif (
            self.editorial_parent_run_id == self.run_id
            or self.editorial_additional_input_tokens is None
            or self.editorial_additional_output_tokens is None
            or self.max_script_revisions != 1
            or self.input_contract != "editorial-role-packets/1"
            or self.review_mode != "independent-readings/1"
            or self.planning_parent_run_id is not None
            or self.initial_script_ref is not None
        ):
            raise ValueError("invalid_editorial_continuation")
        if (self.planning_parent_run_id is None) != (self.planning_continuation_limit is None):
            raise ValueError("planning_continuation_requires_parent_and_limit")
        if self.planning_parent_run_id is not None and (
            self.planning_parent_run_id == self.run_id
            or self.input_contract != "editorial-role-packets/1"
            or self.plan_mode != "own-plan"
            or self.max_plan_revisions != 1
        ):
            raise ValueError("invalid_planning_continuation")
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
        if self.review_mode == "informed-v1" and self.initial_script_ref is not None:
            raise ValueError("initial_script_requires_independent_readings")
        if self.review_mode != "informed-v1" and self.input_contract != "editorial-role-packets/1":
            raise ValueError("independent_readings_require_editorial_inputs")
        if self.initial_script_ref is not None and self.plan_mode == "own-plan":
            raise ValueError("initial_script_does_not_require_new_plan")
        if self.behavior_profile == PRODUCTION and self.editorial_pass != 1:
            raise ValueError("production_uses_one_editorial_configuration")
        if self.editorial_pass > 1 and (
            self.behavior_profile not in (*NARRATIVES, *CANDIDATES)
            or self.initial_script_ref is None
            or self.plan_mode != "fixed-plan"
        ):
            raise ValueError("editorial_rereading_requires_imported_script_and_named_profile")
        if self.behavior_profile in (PRODUCTION, *NARRATIVES, *CANDIDATES) and (
            self.review_mode != "independent-readings/1" or self.input_contract != "editorial-role-packets/1"
        ):
            raise ValueError("editorial_behavior_requires_independent_readings")
        return self


def command_payload(command):
    """Keep fingerprints of pre-policy strict commands stable."""
    payload = command.model_dump(mode="json")
    if command.plan_editorial_policy is None:
        payload.pop("plan_editorial_policy")
    if not command.editorial_terminal_cut:
        payload.pop("editorial_terminal_cut")
    if command.episode_editorial_policy is None:
        payload.pop("episode_editorial_policy")
    if command.initial_writing_cost_usd is None:
        payload.pop("initial_writing_cost_usd")
    if command.recording is None:
        payload.pop("recording")
    if command.material_parent_run_id is None:
        payload.pop("material_parent_run_id")
    if command.behavior_profile is None:
        payload.pop("behavior_profile")
    if command.editorial_pass == 1:
        payload.pop("editorial_pass")
    if command.planning_parent_run_id is None:
        payload.pop("planning_parent_run_id")
        payload.pop("planning_continuation_limit")
    if command.editorial_parent_run_id is None:
        for field in (
            "editorial_parent_run_id",
            "editorial_additional_input_tokens",
            "editorial_additional_output_tokens",
        ):
            payload.pop(field)
    if command.review_mode == "informed-v1":
        for field in ("review_mode", "max_script_revisions", "initial_script_ref"):
            payload.pop(field)
    if command.review_anchor_policy == "strict":
        payload.pop("review_anchor_policy")
    if command.input_contract == "legacy-author-materials/1":
        payload.pop("input_contract")
        payload.pop("fixed_plan_input_ref")
    if command.plan_mode == "own-plan" and command.input_contract == "legacy-author-materials/1":
        # The broad root is a selector, not a source dependency: its plan must not enter the read closure.
        payload["author_ref"] = {"selector": "staged-author", "record_id": str(command.author_ref.record_id)}
    if command.plan_mode == "fixed-plan":
        for field in ("plan_mode", "planner_profile_ref", "plan_reviewer_profile_ref", "max_plan_revisions"):
            payload.pop(field)
    return payload
