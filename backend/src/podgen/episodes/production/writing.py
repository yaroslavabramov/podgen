"""Native writing commands and cumulative allowances across material continuations."""

from uuid import UUID, uuid5

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict, ContractError
from podgen.runtime.editorial import episode_editorial_policy
from podgen.runtime.editorial.contracts import WritingRunCommand
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.editorial.material_handoff import MaterialPending
from podgen.runtime.editorial.reading_workflow import REVISION_STAGES
from podgen.writing import plan_editing

from . import material_requests


def command(config, journal, progress):
    runs = progress.get("writing_runs", [])
    parent = UUID(runs[-1]) if runs else None
    run_id = uuid5(config.run_id, "writing/1:" + str(len(runs)))
    fixed_plan = None
    if parent is not None:
        previous = WritingRunCommand.model_validate(progress["writing_commands"][str(parent)])
        if previous.fixed_plan_input_ref is not None:
            fixed_plan = previous.fixed_plan_input_ref
        else:
            from podgen.runtime.editorial.reusable_plan import export_plan_ref

            fixed_plan = export_plan_ref(journal, parent)
    return WritingRunCommand(
        run_id=run_id,
        project_id=journal.project,
        actor_id=journal.repo.actor_id,
        case_id=str(config.run_id),
        author_ref=RuntimeRef.model_validate(progress["materials_ref"]),
        writer_profile_ref=config.settings.writer_profile_ref,
        reviewer_profile_ref=config.settings.reviewer_profile_ref,
        planner_profile_ref=config.settings.planner_profile_ref if parent is None else None,
        plan_reviewer_profile_ref=config.settings.plan_reviewer_profile_ref if parent is None else None,
        plan_mode="own-plan" if parent is None else "fixed-plan",
        fixed_plan_input_ref=fixed_plan,
        review_mode="independent-readings/1",
        max_plan_revisions=1,
        plan_editorial_policy=progress[plan_editing.KEY] if parent is None else None,
        max_script_revisions=episode_editorial_policy.ORDINARY_PASSES - progress.get("revisions_used", 0),
        initial_script_ref=progress.get("continuation_script_ref"),
        # The first run records the dialogue; a material continuation revises the saved recording.
        recording=dict(hosts=config.hosts.model_dump(mode="json"))
        if config.hosts is not None and progress.get("continuation_script_ref") is None
        else None,
        material_parent_run_id=parent,
        episode_editorial_policy=progress[episode_editorial_policy.KEY],
        initial_writing_cost_usd=progress[episode_editorial_policy.INITIAL_COST_KEY]
        if parent is None
        else None,
        limits=config.settings.writing_limits,
    )


def completed_revisions(journal, run_id, result):
    if refs := result.get("output_refs"):
        return sum(stage in refs for stage in REVISION_STAGES)
    count = 0
    attempts = journal.attempts_many(run_id, REVISION_STAGES)
    for rows in attempts.values():
        row = rows[-1] if rows else None
        if row and row["status"] == "completed":
            value = journal.output(row)
            if value.get("contract") != "writer-material-request/1":
                count += 1
    return count


def advance(writer, state, project):
    """Resolve the saved command. Only the episode coordinator moves the head."""
    current = state.pending_command()
    last = current.max_script_revisions + 1
    try:
        finished = writer.execute(current)
    except MaterialPending as pending:
        if pending.run_id != current.run_id:
            raise Conflict("episode_writing_run_changed") from None
        if pending.stage in {f"revise-{last}", f"reader-review-{last}", f"fact-review-{last}"}:
            raise ContractError(episode_editorial_policy.LOCAL_REPAIR_REQUIRES_MATERIAL) from None
        state.data["pending_research_run_id"] = str(pending.research_child())
        return "research_handoff", None

    result = finished.result
    journal = WritingJournal(writer.repo, project)
    used = state.complete(current.run_id, result, completed_revisions(journal, current.run_id, result))
    if used > episode_editorial_policy.ORDINARY_PASSES + 1:
        raise ContractError("episode_revision_allowance_exhausted")
    if result.get("review_status") == "keep":
        if finished.validated is None or finished.validated.outcome["status"] != "keep":
            raise ContractError("episode_native_keep_outcome_missing")
        state.data["outcome_ref"] = result["outcome_ref"]
        return "audio", finished.validated
    stage = f"revise-{last}"
    if result.get("stage") == stage or stage in result.get("output_refs", {}):
        raise ContractError(
            episode_editorial_policy.LOCAL_REPAIR_REQUIRES_MATERIAL
            if result.get("review_status") == "needs_material"
            else episode_editorial_policy.LOCAL_REPAIR_EXHAUSTED
        )
    questions, script = material_requests.material_questions(journal, result)
    if not questions:
        raise ContractError(result.get("failure_code") or "episode_writing_not_kept")
    state.request_materials(questions, script)
    return "terminal_materials", None
