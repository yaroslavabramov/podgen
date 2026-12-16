"""Stage identity and direct current-state reads for the private execution journal."""

from copy import deepcopy

from podgen.domain.errors import Conflict
from podgen.persistence.database import query
from podgen.persistence.execution.descriptors import DescriptorCache
from podgen.persistence.execution.reads import current_inputs
from podgen.persistence.read_authorization import authorization_state, checked_node, read_connection

from . import access


def stage_for_attempt(journal, run_id, attempt_id):
    """Find a stage by its actual attempt header in either storage generation."""
    with read_connection(journal.repo) as tx:
        access.run_access(journal.repo, tx, journal.project, run_id)
        rows = (
            query(
                tx,
                """SELECT stage,NULL::uuid AS entry_id,NULL::uuid AS input_set_id FROM evaluation_model_invocations
               WHERE project_id=:p AND run_id=:r AND invocation_id=:a
               UNION ALL SELECT data->'attempt'->>'stage',entry_id,input_set_id FROM execution_entries
               WHERE project_id=:p AND run_id=:r AND attempt_id=:a AND data->'attempt' IS NOT NULL""",
                p=journal.project,
                r=run_id,
                a=attempt_id,
            )
            .mappings()
            .all()
        )
        _authorize(journal.repo, tx, journal.project, run_id, [r for r in rows if r["entry_id"]])
        stages = {r["stage"] for r in rows}
        if len(stages) > 1:
            raise Conflict("attempt_stage_binding_mismatch")
        return next(iter(stages), None)


def _authorize(repo, tx, project, run_id, rows):
    access.input_sets(repo, tx, project, run_id, [(s, False) for s in {row["input_set_id"] for row in rows}])
    access.entry_privacy(tx, project, [row["entry_id"] for row in rows])


@current_inputs
def project_attempts_many(repo, project, run_id, stages):
    from .current_state import attempts_many

    state = authorization_state(repo)
    with read_connection(repo) as tx:
        if state is None or state.owner is None or state.owner.lock is not None:
            return attempts_many(repo, tx, project, run_id, stages)
        snapshots = checked_node(
            repo, tx, ("stage_descriptors", project), lambda: DescriptorCache(max_entries=64)
        )
        selected = {stage: deepcopy(snapshots.get((run_id, stage))) for stage in stages}
        missing = [stage for stage, rows in selected.items() if rows is None]
        if missing:
            for stage, rows in attempts_many(repo, tx, project, run_id, missing).items():
                snapshots.remember((run_id, stage), rows)
                selected[stage] = rows
        return selected
