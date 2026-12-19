"""Stage identity and direct current-state reads for the private execution journal."""

from podgen.persistence.database import query
from podgen.persistence.read_authorization import read_connection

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


def project_attempts_many(repo, project, run_id, stages):
    from .current_state import attempts_many

    with read_connection(repo) as tx:
        return attempts_many(repo, tx, project, run_id, stages)
