"""Versioned role stages and profiles; historical runs retain their three-stage contract."""

from podgen.writing import plan_editing
from podgen.writing.projection_versions import CURRENT
from podgen.writing.roles import WriteOutput

from .contracts import PLANNING_STAGES
from .reading_workflow import base_stage, reading_stages


def stages_for(command):
    if command.editorial_parent_run_id is not None:
        from .editorial_continuation import STAGES as continuation_stages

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
    reading_audit_consistency_contract=None,
):
    from podgen.writing.reading_audit.registry import model as audit_model

    if base_stage(stage) in ("reader-review", "fact-review"):
        return audit_model(stage, consistency_contract=reading_audit_consistency_contract)
    stage = base_stage(stage)
    if stage.startswith("plan"):
        from podgen.writing.planning_roles import PlanReviewOutput
        from podgen.writing.planning_versions import planning_model

        return PlanReviewOutput if stage.startswith("plan-review") else planning_model(projection_version)
    return WriteOutput


def prompt_stage(stage):
    stage = base_stage(stage)
    return "plan-review" if stage == "plan-review-revised" else stage
