"""Stage identity and direct current-state reads for the private execution journal."""

from copy import deepcopy

from podgen.persistence.database import query
from podgen.persistence.execution.descriptors import DescriptorCache
from podgen.persistence.execution.reads import current_inputs
from podgen.persistence.read_authorization import authorization_state, checked_node, read_connection

from . import access


def stage_for_attempt(journal, run_id, attempt_id):
    from .current_state import authorize_history

    with read_connection(journal.repo) as tx:
        access.run_access(journal.repo, tx, journal.project, run_id)
        stage = query(
            tx,
            """SELECT stage FROM execution_attempt_states
                WHERE project_id=:p AND run_id=:r AND attempt_id=:a""",
            p=journal.project,
            r=run_id,
            a=attempt_id,
        ).scalar_one_or_none()
        if stage is not None:
            authorize_history(journal.repo, tx, journal.project, run_id, [attempt_id])
        return stage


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
