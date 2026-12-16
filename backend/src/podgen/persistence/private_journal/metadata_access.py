"""Read descriptors and their live ownership facts in the same SQL snapshot."""

from podgen.domain.errors import AccessDenied
from podgen.persistence.access_facts import access_facts
from podgen.persistence.database import one, query
from podgen.persistence.execution.entry_denials import ENTRY_DENIED
from podgen.persistence.project_access import allows_evaluation
from podgen.persistence.read_authorization import authorization_state, checked_node

from . import access


def remember_role(repo, tx, project, role):
    if not allows_evaluation(repo.purpose, role):
        raise AccessDenied()
    facts = access_facts(repo, tx)
    if facts is not None:
        facts.roles[project] = dict(role=role)


def _run(repo, tx, project, run_id, actor):
    checked_node(
        repo,
        tx,
        ("private_run_owner", project, run_id),
        lambda: dict(actor_id=actor),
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
    remember_role(repo, tx, project, row["reader_role"])
    if row["run_id"] is None:
        return None
    if row["actor_id"] != repo.actor_id:
        raise AccessDenied()
    _run(repo, tx, project, run_id, row["actor_id"])
    return {key: value for key, value in row.items() if key != "reader_role"}


def entries(repo, tx, project, references, *, include_payload, prefetch_bytes=False):
    return _entries(
        repo,
        tx,
        project,
        include_payload,
        "e.archive_ids && CAST(:ids AS uuid[])",
        prefetch_bytes=prefetch_bytes,
        ids=list({ref.record_id for ref in references}),
    )


def attempt_entries(repo, tx, project, run_id, attempt, cursor, end, limit, *, include_payload):
    return _entries(
        repo,
        tx,
        project,
        include_payload,
        """e.run_id=:run AND e.attempt_id=:attempt AND e.revision>:cursor AND e.revision<=:end
        AND jsonb_path_exists(e.archive_views, '$[*].event') ORDER BY e.revision LIMIT :batch""",
        prefetch_bytes=include_payload,
        run=run_id,
        attempt=attempt,
        cursor=cursor,
        end=end,
        batch=limit,
    )


def _entries(repo, tx, project, include_payload, selector, *, prefetch_bytes, **params):
    columns = "e.entry_id,e.run_id,e.input_set_id,e.projection_version,e.archive_views,e.revision"
    if include_payload:
        columns += ",e.owned_objects,e.archive_payloads"
    if include_payload and prefetch_bytes:
        # Keep a 64-entry page below 8 MiB of extra wire data. Large entries
        # are read individually only when the caller asks for their bytes.
        columns += """,
        CASE WHEN (SELECT sum(CAST(value->>'byte_length' AS bigint))
                   FROM jsonb_each(e.owned_objects)) <= 131072 THEN ARRAY(
            SELECT (SELECT o.body FROM execution_objects o
                    WHERE o.project_id=e.project_id AND o.storage_key=b.value->>'storage_key'
                      AND o.sha256=b.value->>'sha256' AND o.media_type=b.value->>'media_type'
                      AND o.byte_length=CAST(b.value->>'byte_length' AS bigint))
            FROM jsonb_each(e.owned_objects) b ORDER BY b.key COLLATE "C"
        ) END AS wire_bytes"""
    return read_entries(repo, tx, project, columns, selector, **params)


def read_entries(repo, tx, project, columns, selector, **params):
    """Read a private projection together with its run, input and privacy facts."""
    rows = list(
        query(
            tx,
            f"""SELECT {columns},w.actor_id AS run_actor,
        m.role AS reader_role,({ENTRY_DENIED}) AS denied
        FROM execution_entries e JOIN evaluation_writing_runs w USING(project_id,run_id)
        LEFT JOIN project_members m ON m.project_id=e.project_id AND m.actor_id=:actor
        WHERE e.project_id=:p AND {selector}""",
            p=project,
            actor=repo.actor_id,
            **params,
        ).mappings()
    )
    if not rows:
        return rows
    remember_role(repo, tx, project, rows[0]["reader_role"])
    if any(row["denied"] for row in rows):
        raise AccessDenied()
    runs = {}
    for row in rows:
        run_id, set_id = row["run_id"], row["input_set_id"]
        _run(repo, tx, project, run_id, row["run_actor"])
        # execution_entries has a non-deferrable exact (project,run,input) FK.
        checked_node(repo, tx, ("private_input_owner", project, run_id, set_id), lambda: True)
        runs.setdefault(run_id, set()).add(set_id)
    for run_id, sets in runs.items():
        access.input_sets(repo, tx, project, run_id, [(s, False) for s in sets])
    return rows
