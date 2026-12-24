"""Read descriptors and their live ownership facts in the same SQL snapshot."""

from podgen.domain.errors import AccessDenied
from podgen.persistence.access_facts import access_facts
from podgen.persistence.database import one, query
from podgen.persistence.project_access import allows_private, member_sql


def remember_role(repo, tx, project, role):
    if not allows_private(role):
        raise AccessDenied()
    facts = access_facts(repo, tx)
    if facts is not None:
        facts.roles[project] = dict(role=role)


def run(repo, tx, project, run_id):
    row = one(
        tx,
        f"""SELECT r.*,m.role AS reader_role FROM ({member_sql(repo, project)}) m
        LEFT JOIN writing_runs r ON r.project_id=:p AND r.run_id=:r""",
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
    return {key: value for key, value in row.items() if key != "reader_role"}


def entries(repo, tx, project, references, *, include_payload, prefetch_bytes=False):
    return _entries(
        repo,
        tx,
        project,
        include_payload,
        "c.record_id = ANY(CAST(:ids AS uuid[]))",
        prefetch_bytes=prefetch_bytes,
        ids=list({ref.record_id for ref in references}),
    )


def attempt_entries(repo, tx, project, run_id, attempt, cursor, end, limit, *, include_payload):
    return _entries(
        repo,
        tx,
        project,
        include_payload,
        """e.run_id=:run AND e.attempt_id=:attempt AND (e.revision,c.position)>(:cursor,:position) AND e.revision<=:end
        AND c.event_kind IS NOT NULL ORDER BY e.revision,c.position LIMIT :batch""",
        prefetch_bytes=include_payload,
        run=run_id,
        attempt=attempt,
        cursor=cursor[0],
        position=cursor[1],
        end=end,
        batch=limit,
    )


def _entries(repo, tx, project, include_payload, selector, *, prefetch_bytes, **params):
    columns = """e.entry_id,e.run_id,e.last_input_id,e.revision,c.record_id,c.record_kind,
        c.position,c.event_kind,c.source_turn_index"""
    if include_payload:
        columns += ",c.file_keys,c.payload"
    if include_payload and prefetch_bytes:
        # One page may prefetch at most 64 x 128 KiB. Larger files are read on demand.
        columns += """, ARRAY(
            SELECT CASE WHEN o.byte_length<=131072/cardinality(c.file_keys) THEN o.body END
            FROM unnest(c.file_keys) WITH ORDINALITY k(key,n)
            LEFT JOIN execution_objects o ON o.project_id=c.project_id AND o.storage_key=k.key
            ORDER BY k.n
        ) AS wire_bytes"""
    return read_entries(repo, tx, project, columns, selector, **params)


def read_entries(repo, tx, project, columns, selector, **params):
    rows = list(
        query(
            tx,
            f"""SELECT {columns},m.role AS reader_role
        FROM execution_entries e JOIN writing_records c USING(project_id,entry_id)
        LEFT JOIN ({member_sql(repo, project)}) m ON true
        WHERE e.project_id=:p AND {selector}""",
            p=project,
            actor=repo.actor_id,
            **params,
        ).mappings()
    )
    if not rows:
        return rows
    remember_role(repo, tx, project, rows[0]["reader_role"])
    return rows
