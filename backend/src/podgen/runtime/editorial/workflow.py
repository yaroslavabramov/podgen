"""Stage names, the review workflow, the episode editorial policy and stage output models."""

import json
from uuid import uuid5

from pydantic import ValidationError

from podgen.domain.canonical import load_unique_json as load_unique_json
from podgen.domain.contracts.common import RuntimeRef
from podgen.research.materials.contracts import is_research
from podgen.writing import plan_editing
from podgen.writing.author_reply import MaterialRequest, offered
from podgen.writing.model_policy import BASES as BASES
from podgen.writing.model_policy import EXPANSIONS
from podgen.writing.model_policy import base_stage as base_stage
from podgen.writing.model_references import bind_schema
from podgen.writing.plan_editing import contract
from podgen.writing.plan_review_descriptions import describe_plan_review
from podgen.writing.planning_descriptions import describe_plan
from podgen.writing.planning_roles import PlanReviewOutput
from podgen.writing.planning_schema import planning_schema
from podgen.writing.planning_versions import planning_model
from podgen.writing.reading_audit.registry import model as audit_model
from podgen.writing.reading_audit.registry import schema as audit_schema
from podgen.writing.revision.assignment import required
from podgen.writing.roles import WriteOutput, WriteSection

VERSION = "independent-readings/1"
ORDINARY_PASSES = 2


def round_stage(base, index):
    return base if index == 0 else f"{base}-{index}"


def reading_stages(max_revisions, *, expand_after=0):
    stages = ["draft"]
    for index in range(max_revisions + 1):
        stages.extend(round_stage(base, index) for base in BASES)
        if index < max_revisions:
            revision = round_stage("revise", index + 1)
            stages.append(revision)
            if index < expand_after:
                stages.append(EXPANSIONS[revision])
    return tuple(stages)


ALL_READING_STAGES = reading_stages(ORDINARY_PASSES + 1, expand_after=ORDINARY_PASSES)[1:]
SCRIPT_STAGES = ("draft", "revise", *(s for s in ALL_READING_STAGES if base_stage(s) == "revise"))
# An expansion belongs to the revision that commissioned it. It has its own
# journal entry, but never spends another revision from the episode allowance.
REVISION_STAGES = tuple(round_stage("revise", i) for i in range(1, ORDINARY_PASSES + 2))


def is_reading(stage):
    return base_stage(stage) in BASES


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


def unwrap_author_result(raw, stage):
    if not offered(stage):
        return raw
    try:
        data = load_unique_json(raw)
    except ValueError as error:
        raise RoleOutputError([{"code": "invalid_author_result_json"}]) from error
    if not isinstance(data, dict) or set(data) != {"result"} or not isinstance(data["result"], dict):
        raise RoleOutputError([{"code": "expected_author_result"}])
    work = data["result"]
    if "material_request" in work:
        try:
            return MaterialRequest.model_validate(work)
        except ValidationError as error:
            raise RoleOutputError(
                [dict(path=list(e["loc"]), type=e["type"], message=e["msg"]) for e in error.errors()]
            ) from error
    try:
        return json.dumps(work, ensure_ascii=False, allow_nan=False)
    except ValueError as error:
        raise RoleOutputError([{"code": "invalid_author_result_json"}]) from error


def validate_output(stage, raw, *, speaker_labels):
    try:
        load_unique_json(raw)
        parsed = WriteOutput.model_validate_json(raw)
        if {utterance.speaker for utterance in parsed.utterances} != set(speaker_labels):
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


def stages_for(command, *, expansion=True):
    if command.editorial_parent_run_id is not None:
        continuation_stages = STAGES

        return continuation_stages
    planning = (
        plan_editing.stages(continuation=command.planning_parent_run_id is not None)
        if command.plan_mode == "own-plan"
        else ()
    )
    ceiling = command.max_script_revisions + int(command.episode_editorial_policy is not None)
    regular = command.max_script_revisions if expansion and command.episode_editorial_policy else 0
    return (*planning, *reading_stages(ceiling, expand_after=regular))


def profile_for(command, stage):
    stage = plan_editing.role(base_stage(stage))
    if stage in ("plan", "plan-revise"):
        return command.planner_profile_ref
    if stage in ("plan-review", "plan-review-revised"):
        return command.plan_reviewer_profile_ref
    return (
        command.reviewer_profile_ref
        if stage in ("reader-review", "fact-review")
        else command.writer_profile_ref
    )


def output_model(stage):

    if base_stage(stage) in ("reader-review", "fact-review"):
        return audit_model(stage)
    stage = base_stage(stage)
    if stage.startswith("plan"):
        return PlanReviewOutput if stage.startswith("plan-review") else planning_model()
    return WriteOutput


def response_schema(stage, *, materials=None):
    if base_stage(stage) in ("reader-review", "fact-review"):
        return audit_schema(stage, research=is_research(getattr(materials, "packet", None)))
    if stage == "draft" and is_research(getattr(materials, "packet", None)) and materials.format == "solo":
        return WriteSection.model_json_schema()
    schema = planning_schema(output_model(stage).model_json_schema())
    if stage in ("plan", "plan-revise"):
        describe_plan(schema)
    if stage.startswith("plan-review"):
        describe_plan_review(schema)
    return schema


def stage_schema(command, materials, stage, references, **options):
    """Manifest creation and recovery must compile identical schema templates."""

    if stage in plan_editing.DEDICATED:
        return contract.schema(stage, None)
    base = bind_schema(
        response_schema(plan_editing.role(stage), materials=materials, **options),
        references,
    )
    return contract.schema(stage, base)
