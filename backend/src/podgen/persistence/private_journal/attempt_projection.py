"""Stage identity and direct current-state reads for the private execution journal."""

from podgen.domain.errors import Conflict
from podgen.persistence.database import query
from podgen.persistence.execution.reads import current_inputs
from podgen.persistence.read_authorization import _read_connection

from . import access


def stage_for_attempt(journal, run_id, attempt_id):
    """Find a stage by its actual attempt header in either storage generation."""
    with _read_connection(journal.repo) as tx:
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
def project_attempts(repo, project, run_id, stage):
    from .current_state import attempts

    with _read_connection(repo) as tx:
        return attempts(repo, tx, project, run_id, stage)


@current_inputs
def project_attempts_many(repo, project, run_id, stages):
    from .current_state import attempts_many

    with _read_connection(repo) as tx:
        return attempts_many(repo, tx, project, run_id, stages)
