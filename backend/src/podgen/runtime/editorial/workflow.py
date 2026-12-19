"""Stage names, the review workflow, the episode editorial policy and stage output models."""

from uuid import uuid5

from pydantic import ValidationError

from podgen.domain.canonical import load_unique_json as load_unique_json
from podgen.domain.contracts.common import RuntimeRef
from podgen.runtime.editorial.contracts import PLANNING_STAGES
from podgen.writing import ending_guidance, plan_editing
from podgen.writing.model_policy import BASES as BASES
from podgen.writing.model_policy import base_stage as base_stage
from podgen.writing.plan_review_descriptions import describe_plan_review, validate_schema_version
from podgen.writing.planning_schema import planning_schema
from podgen.writing.projection_versions import CURRENT, validate_version
from podgen.writing.revision.assignment import required
from podgen.writing.roles import EditorialFeedback, WriteOutput

VERSION = "independent-readings/1"


def round_stage(base, index):
    return base if index == 0 else f"{base}-{index}"


def reading_stages(max_revisions):
    stages = ["draft"]
    for index in range(max_revisions + 1):
        stages.extend(round_stage(base, index) for base in BASES)
        if index < max_revisions:
            stages.append(round_stage("revise", index + 1))
    return tuple(stages)


ALL_READING_STAGES = reading_stages(3)[1:]
REVISION_STAGES = tuple(stage for stage in ALL_READING_STAGES if base_stage(stage) == "revise")


def is_reading(stage):
    return stage == "review" or base_stage(stage) in BASES


def round_ref(run_id, index):
    return RuntimeRef(record_kind="tool_execution", record_id=uuid5(run_id, f"reading-round:{index}"))


def outcome_ref(run_id):
    return RuntimeRef(record_kind="tool_execution", record_id=uuid5(run_id, "independent-reading-outcome"))


def combine(readings, *, shortfall=None):
    from podgen.writing.reading_audit.consistency import validate

    for review in readings.values():
        validate(review)
    if any(r["research_requests"] or r["recommendation"] == "needs_material" for r in readings.values()):
        return dict(recommendation="needs_material", reason="necessary_material_requested")
    if shortfall:
        return dict(recommendation="revise", reason="solo_script_too_short", shortfall=shortfall)
    if any(
        r["recommendation"] == "revise"
        or any(f["priority"] in ("blocking", "important") for f in r["findings"])
        for r in readings.values()
    ):
        return dict(recommendation="revise", reason="required_changes_from_independent_readings")
    return dict(recommendation="keep", reason="both_independent_readings_keep")


POLICY_VERSION = "episode-editorial/1"
KEY = "episode_editorial_policy"
INITIAL_COST_KEY = "initial_writing_cost_usd"
ORDINARY_PASSES = 2
LOCAL_REPAIR_EXHAUSTED = "episode_final_local_repair_exhausted"
LOCAL_REPAIR_REQUIRES_MATERIAL = "episode_final_local_repair_requires_material"


def repair_round(command):
    if command.get(KEY) == POLICY_VERSION:
        return command["max_script_revisions"] + 1
    return None


def may_rewrite(command, index, readings, *, short):
    return index < command["max_script_revisions"] or (
        not short and repair_round(command) == index + 1 and _has_local_work(readings)
    )


def _has_local_work(readings):
    """Admit a repair only if all required work is addressed and has local scope."""
    has_work = False
    for review in readings.values():
        findings = [finding for finding in review["findings"] if required(finding)]
        if not findings:
            continue
        if review["revision_scope"]["scale"] != "local" or any(not f["anchors"] for f in findings):
            return False
        has_work = True
    return has_work


class RoleOutputError(ValueError):
    def __init__(self, details):
        self.details = details
        super().__init__("role_output_validation_failed")


def validate_output(stage, raw, *, speaker_labels, draft=None):
    try:
        load_unique_json(raw)
        parsed = (EditorialFeedback if stage == "review" else WriteOutput).model_validate_json(raw)
        if stage == "review":
            parsed.validate_against(WriteOutput.model_validate(draft))
            if parsed.reading_mode != "informed":
                raise ValueError("review_access_mode_mismatch")
        elif {utterance.speaker for utterance in parsed.utterances} != set(speaker_labels):
            raise ValueError("speaker_labels_mismatch")
        return parsed.model_dump(mode="json")
    except ValidationError as error:
        raise RoleOutputError(
            [
                dict(path=list(e["loc"]), type=e["type"], message=e["msg"])
                for e in error.errors(include_input=False)
            ]
        ) from None
    except ValueError as error:
        known = {
            "duplicate_output_json_key",
            "feedback_utterance_index_out_of_range",
            "feedback_quote_mismatch",
            "review_access_mode_mismatch",
            "speaker_labels_mismatch",
        }
        raise RoleOutputError(
            [dict(code=str(error) if str(error) in known else "output_validation_failed")]
        ) from None


STAGES = ("revise-1", "reader-review-1", "fact-review-1")


def stages_for(command):
    if command.editorial_parent_run_id is not None:
        continuation_stages = STAGES

        return continuation_stages
    if command.plan_editorial_policy:
        planning = plan_editing.stages(
            continuation=command.planning_parent_run_id is not None, policy=command.plan_editorial_policy
        )
        ceiling = command.max_script_revisions + int(command.episode_editorial_policy is not None)
        return (*planning, *reading_stages(ceiling))
    if command.planning_parent_run_id is not None:
        writing = reading_stages(command.max_script_revisions)
        return ("plan-revise", "plan-review-revised", *writing)
    planning = PLANNING_STAGES if command.plan_mode == "own-plan" else ()
    ceiling = command.max_script_revisions + int(command.episode_editorial_policy is not None)
    return (*planning, *reading_stages(ceiling))


def profile_for(command, stage):
    stage = plan_editing.role(base_stage(stage))
    if stage in ("plan", "plan-revise"):
        return command.planner_profile_ref
    if stage in ("plan-review", "plan-review-revised"):
        return command.plan_reviewer_profile_ref
    return (
        command.reviewer_profile_ref
        if stage in ("review", "reader-review", "fact-review")
        else command.writer_profile_ref
    )


def output_model(
    stage,
    *,
    projection_version=CURRENT,
):
    from podgen.writing.reading_audit.registry import model as audit_model

    if base_stage(stage) in ("reader-review", "fact-review"):
        return audit_model(stage)
    stage = base_stage(stage)
    if stage.startswith("plan"):
        from podgen.writing.planning_roles import PlanReviewOutput
        from podgen.writing.planning_versions import planning_model

        return PlanReviewOutput if stage.startswith("plan-review") else planning_model(projection_version)
    return WriteOutput


def prompt_stage(stage):
    stage = base_stage(stage)
    return "plan-review" if stage == "plan-review-revised" else stage


DESCRIPTIONS = {
    "PlanProposal": {"listener_promise": "Understanding promised to this audience, with its scope."},
    "PlanningOpening": {
        "approach": "The opening's explanatory purpose and entry point; the writer chooses its spoken wording.",
        "question_to_open": "The unresolved listener question, independent of which speaker voices it.",
    },
    "PlanningTransitions": {
        "from_previous": "Inference connecting this part to what precedes it.",
        "toward_next": "Inference or unresolved need motivating the next part.",
    },
    "PlanningEnding": {
        "answer_to_deliver": "The conclusion the listener should understand, with its essential scope: planning meaning, not a ready closing speech."
    },
    "PlanningHostFunction": {
        "contribution": "Reasoning and explanatory work owned by this speaker.",
        "interaction_guidance": "How this contribution develops others' reasoning, or advances a solo explanation. Describe its purpose, not prescribed lines or a recurring reaction.",
    },
}


def response_schema(
    stage,
    input_contract,
    *,
    projection_version=CURRENT,
    plan_review_schema_version=None,
):
    from podgen.writing.reading_audit.registry import schema as audit_schema

    if base_stage(stage) in ("reader-review", "fact-review"):
        return audit_schema(stage)
    validate_schema_version(plan_review_schema_version, projection_version)
    schema = output_model(stage, projection_version=projection_version).model_json_schema()
    schema = planning_schema(schema)
    validate_version(projection_version)
    definitions = schema.get("$defs", {})
    if "PlanningAct" in definitions:
        definitions["PlanningAct"]["properties"]["act_id"]["description"] = "Short local act label."
    if "PlanningHostFunction" in definitions:
        definitions["PlanningHostFunction"]["properties"]["speaker_id"]["description"] = (
            "Exact speaker label from the assignment."
        )
    if "PlanProposal" in definitions:
        definitions["PlanProposal"]["properties"]["main_question"]["description"] = (
            "Central question of the episode for this audience; the opening may raise the same question or a local one."
        )
    for name, fields in DESCRIPTIONS.items():
        if name in definitions:
            for field, description in fields.items():
                definitions[name]["properties"][field]["description"] = description
    if stage.startswith("plan-review"):
        schema["properties"]["listener_answer"]["description"] = (
            "Listener understanding this proposed reasoning would enable."
        )
    if stage in ("plan", "plan-revise"):
        from podgen.writing.planning_v9 import describe_plan

        describe_plan(schema)
    if stage.startswith("plan-review"):
        describe_plan_review(schema, version=plan_review_schema_version)
        from podgen.writing.planning_v9 import describe_review

        describe_review(schema)
    ending_guidance.describe(schema, stage)
    return schema


def stage_schema(command, materials, stage, references, **options):
    """Manifest creation and recovery must compile identical schema templates."""
    from podgen.writing import plan_editing
    from podgen.writing.model_references import bind_schema
    from podgen.writing.plan_editing import contract
    from podgen.writing.research_materials.schemas import adapt

    if command.plan_editorial_policy and stage in plan_editing.DEDICATED:
        return contract.schema(stage, None)
    role = plan_editing.role(stage) if command.plan_editorial_policy else stage
    base = bind_schema(
        adapt(materials, stage, response_schema(role, command.input_contract, **options)), references
    )
    return contract.schema(stage, base) if command.plan_editorial_policy else base
