"""Direct current descriptors, with fresh access to every contributing fact."""

from uuid import UUID, uuid5

from podgen.domain.errors import AccessDenied
from podgen.persistence.database import one, query
from podgen.persistence.execution import live
from podgen.persistence.execution.entry_denials import selected_entries_denied
from podgen.persistence.execution.live_query import authorization_for
from podgen.persistence.execution.reads import current_inputs
from podgen.persistence.read_authorization import read_connection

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


def authorize_history(repo, tx, project, run_id, attempts):
    if not attempts:
        return
    check = selected_entries_denied("e.run_id=:r AND e.attempt_id=ANY(CAST(:ids AS uuid[]))")
    row = one(
        tx,
        f"""SELECT ARRAY(SELECT DISTINCT input_set_id FROM execution_state_inputs
          WHERE project_id=:p AND run_id=:r AND attempt_id=ANY(CAST(:ids AS uuid[]))) AS sets,
          {check} AS denied""",
        p=project,
        r=run_id,
        ids=list(attempts),
    )
    if row["denied"]:
        raise AccessDenied()
    # execution_state_inputs has an exact (project, run, set) foreign key.
    # Callers have authorized this run. Check the live resources for every set.
    from podgen.persistence.execution.live import authorize_many

    authorize_many(repo, tx, project, [(s, False) for s in row["sets"]])


def _descriptors(repo, tx, project, run_id, selection, attempts, *, owned, step="", **params):
    """Read only the selected descriptors and the access conditions behind them.

    Public stage lookups require the run owner even when a stage has no rows.
    A step lookup restricts both privacy and input checks to the same step.
    Historical turn reads by evaluators retain their original project scope.
    """
    if repo.purpose != "evaluation":
        raise AccessDenied()
    selector = f"e.run_id=:r AND e.attempt_id={attempts}" + (f" AND e.step_id={step}" if step else "")
    decision = authorization_for(
        f"""SELECT DISTINCT input_set_id AS set_id,false AS action FROM execution_state_inputs
        WHERE project_id=:p AND run_id=:r AND attempt_id={attempts}"""
        + (f" AND step_id={step}" if step else "")
    )
    rows = (
        query(
            tx,
            f"""WITH selected AS MATERIALIZED ({selection}),
        authorized AS MATERIALIZED (
            SELECT a.*, {selected_entries_denied(selector)} AS denied
            FROM evaluation_writing_runs w
            JOIN project_members m ON m.project_id=w.project_id AND m.actor_id=:actor
            CROSS JOIN ({decision}) a
            WHERE w.project_id=:p AND w.run_id=:r AND (NOT :owned OR w.actor_id=:actor)
              AND m.role=ANY(:evaluation_roles)
        )
        SELECT d.descriptor,a.* FROM authorized a LEFT JOIN selected d ON true""",
            **live.principal(repo, project),
            r=run_id,
            owned=owned,
            **params,
        )
        .mappings()
        .all()
    )
    if not rows or rows[0]["denied"]:
        raise AccessDenied()
    live.check_result(project, rows[0])
    return [identity_row(row["descriptor"]) for row in rows if row["descriptor"] is not None]


def attempts_many(repo, tx, project, run_id, stages):
    # Use the adopted descriptor if both storage generations still exist.
    rows = _descriptors(
        repo,
        tx,
        project,
        run_id,
        """SELECT coalesce(current.attempt_id,legacy.invocation_id) AS id,
                  coalesce(current.descriptor,to_jsonb(legacy)) AS descriptor
           FROM (SELECT * FROM evaluation_model_invocations
                 WHERE project_id=:p AND run_id=:r AND stage=ANY(CAST(:stages AS text[]))) legacy
           FULL JOIN (SELECT attempt_id,descriptor FROM execution_attempt_states
                 WHERE project_id=:p AND run_id=:r AND stage=ANY(CAST(:stages AS text[]))) current
           ON current.attempt_id=legacy.invocation_id""",
        "ANY(ARRAY(SELECT id FROM selected))",
        owned=True,
        stages=list(stages),
    )
    grouped = {stage: [] for stage in stages}
    for row in rows:
        grouped[row["stage"]].append(row)
    return {stage: sorted(values, key=lambda r: r["attempt_index"]) for stage, values in grouped.items()}


def turns(journal, tx, root, *, index=None):
    old_filter = " AND turn_index=:n" if index is not None else ""
    step_filter = " AND step_index=:n" if index is not None else ""
    rows = _descriptors(
        journal.repo,
        tx,
        journal.project,
        root["run_id"],
        f"""SELECT coalesce(current.step_id,legacy.invocation_id) AS id,
                  coalesce(current.descriptor,to_jsonb(legacy)) AS descriptor
           FROM (SELECT * FROM evaluation_model_turns
                 WHERE project_id=:p AND root_invocation_id=:a{old_filter}) legacy
           FULL JOIN (SELECT DISTINCT ON (step_index) step_id,step_index,descriptor FROM execution_step_states
                 WHERE project_id=:p AND run_id=:r AND attempt_id=:a{step_filter}
                 ORDER BY step_index,revision DESC) current
           ON current.step_index=legacy.turn_index""",
        ":a",
        step="COALESCE((SELECT id FROM selected),:missing)" if index is not None else "",
        missing=uuid5(root["invocation_id"], f"source-turn:{index}") if index is not None else None,
        a=root["invocation_id"],
        n=index,
        owned=False,
    )
    return sorted(rows, key=lambda row: row["turn_index"])


@current_inputs
def read_turns(repo, journal, root, *, index=None):
    with read_connection(repo) as tx:
        return turns(journal, tx, root, index=index)
