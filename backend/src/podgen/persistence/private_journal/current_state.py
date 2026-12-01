"""Direct current descriptors, with fresh access to every contributing fact."""

from uuid import uuid5

from podgen.domain.errors import AccessDenied
from podgen.persistence.database import one, query
from podgen.persistence.execution.reads import current_inputs
from podgen.persistence.read_authorization import _read_connection

from . import access
from .state import identity_row


def authorize_history(repo, tx, project, run_id, attempts, *, step_id=None):
    if not attempts:
        return
    input_step = " AND step_id=CAST(:step AS uuid)" if step_id is not None else ""
    entry_step = " AND e.step_id=CAST(:step AS uuid)" if step_id is not None else ""
    row = one(
        tx,
        f"""SELECT ARRAY(SELECT DISTINCT input_set_id FROM execution_state_inputs
          WHERE project_id=:p AND run_id=:r AND attempt_id=ANY(CAST(:ids AS uuid[]))
            {input_step}) AS sets,
          EXISTS(SELECT 1 FROM execution_entry_denials d JOIN execution_entries e
            ON e.project_id=d.project_id AND e.entry_id=d.entry_id
            WHERE e.project_id=:p AND e.run_id=:r AND e.attempt_id=ANY(CAST(:ids AS uuid[]))
              {entry_step})
          OR EXISTS(SELECT 1 FROM blob_access_revocations v JOIN execution_entries e
            ON e.project_id=v.project_id AND e.owned_hashes @> ARRAY[v.sha256]
            WHERE e.project_id=:p AND e.run_id=:r AND e.attempt_id=ANY(CAST(:ids AS uuid[]))
              {entry_step}) AS denied""",
        p=project,
        r=run_id,
        ids=list(attempts),
        step=step_id,
    )
    if row["denied"]:
        raise AccessDenied()
    access.input_sets(repo, tx, project, run_id, [(s, False) for s in row["sets"]])


def attempts(repo, tx, project, run_id, stage):
    return attempts_many(repo, tx, project, run_id, [stage])[stage]


def attempts_many(repo, tx, project, run_id, stages):
    access.run_access(repo, tx, project, run_id)
    rows = list(
        query(
            tx,
            "SELECT descriptor FROM execution_attempt_states WHERE project_id=:p AND run_id=:r AND stage=ANY(CAST(:stages AS text[]))",
            p=project,
            r=run_id,
            stages=list(stages),
        ).mappings()
    )
    private = [identity_row(row["descriptor"]) for row in rows]
    legacy = list(
        query(
            tx,
            "SELECT * FROM evaluation_model_invocations WHERE project_id=:p AND run_id=:r AND stage=ANY(CAST(:stages AS text[]))",
            p=project,
            r=run_id,
            stages=list(stages),
        ).mappings()
    )
    result = {row["invocation_id"]: dict(row) for row in legacy}
    result.update((row["invocation_id"], row) for row in private)
    authorize_history(repo, tx, project, run_id, list(result))
    grouped = {stage: [] for stage in stages}
    for row in result.values():
        grouped[row["stage"]].append(row)
    return {stage: sorted(values, key=lambda r: r["attempt_index"]) for stage, values in grouped.items()}


def turns(journal, tx, root, *, index=None):
    repo, project, run_id = journal.repo, journal.project, root["run_id"]
    access.run_access(repo, tx, project, run_id)
    old_filter = " AND turn_index=:n" if index is not None else ""
    step_filter = " AND step_index=:n" if index is not None else ""
    old = list(
        query(
            tx,
            "SELECT * FROM evaluation_model_turns WHERE project_id=:p AND root_invocation_id=:a" + old_filter,
            p=project,
            a=root["invocation_id"],
            n=index,
        ).mappings()
    )
    rows = list(
        query(
            tx,
            "SELECT descriptor,step_id FROM execution_step_states WHERE project_id=:p AND run_id=:r AND attempt_id=:a"
            + step_filter
            + " ORDER BY revision",
            p=project,
            r=run_id,
            a=root["invocation_id"],
            n=index,
        ).mappings()
    )
    result = {row["turn_index"]: dict(row) for row in old}
    for row in rows:
        descriptor = identity_row(row["descriptor"])
        result[descriptor["turn_index"]] = descriptor
    step = None
    if index is not None:
        step = (
            rows[0]["step_id"]
            if rows
            else old[0]["invocation_id"]
            if old
            else uuid5(root["invocation_id"], f"source-turn:{index}")
        )
    authorize_history(repo, tx, project, run_id, [root["invocation_id"]], step_id=step)
    return sorted(result.values(), key=lambda row: row["turn_index"])


@current_inputs
def read_turns(repo, journal, root, *, index=None):
    with _read_connection(repo) as tx:
        return turns(journal, tx, root, index=index)
