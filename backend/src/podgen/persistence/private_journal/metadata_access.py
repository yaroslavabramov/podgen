"""Read descriptors and their live ownership facts in the same SQL snapshot."""

from podgen.domain.errors import AccessDenied
from podgen.persistence.access_facts import access_facts
from podgen.persistence.database import one, query
from podgen.persistence.project_access import allows_evaluation
from podgen.persistence.read_authorization import authorization_state, checked_node

from . import access


def _role(repo, tx, project, role):
    if not allows_evaluation(repo.purpose, role):
        raise AccessDenied()
    facts = access_facts(repo, tx)
    if facts is not None:
        facts.roles[project] = dict(role=role)


def _run(repo, tx, project, run_id, actor, storage):
    checked_node(
        repo,
        tx,
        ("private_run_owner", project, run_id),
        lambda: dict(actor_id=actor, execution_storage=storage),
    )


def run(repo, tx, project, run_id):
    state = authorization_state(repo, tx)
    # Run status is mutable. Only a read operation has a fixed, read-only snapshot.
    if state is None or state.owner is None:
        return _load_run(repo, tx, project, run_id)
    row = checked_node(
        repo, tx, ("writing_run", project, run_id), lambda: _load_run(repo, tx, project, run_id)
    )
    return dict(row) if row else None


def _load_run(repo, tx, project, run_id):
    row = one(
        tx,
        """SELECT r.*,m.role AS reader_role FROM project_members m
        LEFT JOIN evaluation_writing_runs r ON r.project_id=m.project_id AND r.run_id=:r
        WHERE m.project_id=:p AND m.actor_id=:actor""",
        p=project,
        r=run_id,
        actor=repo.actor_id,
    )
    if row is None:
        raise AccessDenied()
    _role(repo, tx, project, row["reader_role"])
    if row["run_id"] is None:
        return None
    if row["actor_id"] != repo.actor_id:
        raise AccessDenied()
    _run(repo, tx, project, run_id, row["actor_id"], row["execution_storage"])
    return {key: value for key, value in row.items() if key != "reader_role"}


def entries(repo, tx, project, references, *, include_payload):
    columns = (
        "e.*"
        if include_payload
        else "e.entry_id,e.run_id,e.input_set_id,e.projection_version,e.archive_views"
    )
    rows = list(
        query(
            tx,
            f"""SELECT {columns},w.actor_id AS run_actor,w.execution_storage AS run_storage,
        m.role AS reader_role,
        EXISTS(SELECT 1 FROM execution_entry_denials d
            WHERE d.project_id=e.project_id AND d.entry_id=e.entry_id)
        OR EXISTS(SELECT 1 FROM blob_access_revocations v
            WHERE v.project_id=e.project_id AND e.owned_hashes @> ARRAY[v.sha256]) AS denied
        FROM execution_entries e JOIN evaluation_writing_runs w USING(project_id,run_id)
        LEFT JOIN project_members m ON m.project_id=e.project_id AND m.actor_id=:actor
        WHERE e.project_id=:p AND e.archive_ids && CAST(:ids AS uuid[])""",
            p=project,
            actor=repo.actor_id,
            ids=list({ref.record_id for ref in references}),
        ).mappings()
    )
    if not rows:
        return rows
    _role(repo, tx, project, rows[0]["reader_role"])
    if any(row["denied"] for row in rows):
        raise AccessDenied()
    runs = {}
    for row in rows:
        run_id, set_id = row["run_id"], row["input_set_id"]
        _run(repo, tx, project, run_id, row["run_actor"], row["run_storage"])
        # execution_entries has a non-deferrable exact (project,run,input) FK.
        checked_node(repo, tx, ("private_input_owner", project, run_id, set_id), lambda: True)
        runs.setdefault(run_id, set()).add(set_id)
    for run_id, sets in runs.items():
        access.input_sets(repo, tx, project, run_id, [(s, False) for s in sets])
    return rows
