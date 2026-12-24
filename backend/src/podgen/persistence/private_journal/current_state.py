"""Read current descriptors under the reader's role."""

from uuid import UUID

from podgen.domain.errors import AccessDenied
from podgen.persistence.database import query
from podgen.persistence.project_access import PRIVATE_ROLES, member_sql
from podgen.persistence.read_authorization import read_connection

from .metadata_access import remember_role

UUID_FIELDS = frozenset(
    {
        "project_id",
        "run_id",
        "invocation_id",
        "root_invocation_id",
        "request_record_id",
        "parent_invocation_id",
        "output_record_id",
    }
)


def identity_row(value):
    return {
        key: UUID(child) if key in UUID_FIELDS and isinstance(child, str) else child
        for key, child in value.items()
    }


def _descriptors(repo, tx, project, run_id, selection, *, owned, **params):
    """Read the selected descriptors with the reader's role. Stage lookups require the run owner."""
    rows = (
        query(
            tx,
            f"""WITH selected AS MATERIALIZED ({selection}),
        authorized AS MATERIALIZED (
            SELECT m.role AS reader_role
            FROM writing_runs w
            CROSS JOIN ({member_sql(repo, project)}) m
            WHERE w.project_id=:p AND w.run_id=:r AND (NOT :owned OR w.actor_id=:actor)
              AND m.role=ANY(:private_roles)
        )
        SELECT d.descriptor,a.* FROM authorized a LEFT JOIN selected d ON true""",
            p=project,
            actor=repo.actor_id,
            private_roles=list(PRIVATE_ROLES),
            r=run_id,
            owned=owned,
            **params,
        )
        .mappings()
        .all()
    )
    if not rows:
        raise AccessDenied()
    remember_role(repo, tx, project, rows[0]["reader_role"])
    return [identity_row(row["descriptor"]) for row in rows if row["descriptor"] is not None]


def attempts_many(repo, tx, project, run_id, stages):
    rows = _descriptors(
        repo,
        tx,
        project,
        run_id,
        """SELECT attempt_id AS id,descriptor FROM execution_attempt_states
           WHERE project_id=:p AND run_id=:r AND stage=ANY(CAST(:stages AS text[]))""",
        owned=True,
        stages=list(stages),
    )
    grouped = {stage: [] for stage in stages}
    for row in rows:
        grouped[row["stage"]].append(row)
    return {stage: sorted(values, key=lambda r: r["attempt_index"]) for stage, values in grouped.items()}


def turns(journal, tx, root, *, index=None):
    step_filter = " AND step_index=:n" if index is not None else ""
    rows = _descriptors(
        journal.repo,
        tx,
        journal.project,
        root["run_id"],
        f"""SELECT DISTINCT ON (step_index) step_id AS id,descriptor FROM execution_step_states
           WHERE project_id=:p AND run_id=:r AND attempt_id=:a{step_filter}
           ORDER BY step_index,revision DESC""",
        a=root["invocation_id"],
        n=index,
        owned=False,
    )
    return sorted(rows, key=lambda row: row["turn_index"])


def read_turns(repo, journal, root, *, index=None):
    with read_connection(repo) as tx:
        return turns(journal, tx, root, index=index)
