"""One indexed metadata closure; successful loading is never an access decision."""

from uuid import UUID

from podgen.domain.errors import AccessDenied

from .blob_access import BLOB_COLUMNS
from .database import query
from .execution.entry_denials import ENTRY_DENIED, HAS_DENIALS, LINKED_ENTRY


def sources(predicate):
    """One live decision per producing input set, regardless of its receipt count."""
    return f"""
    SELECT l.runtime_record_id,e.input_set_id,
        bool_or(CASE WHEN {HAS_DENIALS} THEN {ENTRY_DENIED} ELSE false END) AS denied
    {LINKED_ENTRY}
    WHERE l.project_id=:p AND {predicate}
    GROUP BY l.runtime_record_id,e.input_set_id
    """


# UNION bounds cycles by identity. The caller still validates every typed edge,
# principal, audience and active-path cycle through ScopeAccess before returning.
# Already loaded nodes have complete snapshot-local closures and need no reload.
SQL = f"""
WITH RECURSIVE runtime_reach(record_id) AS (
    SELECT unnest(CAST(:ids AS uuid[]))
    UNION
    SELECT edge.target_record_id
    FROM runtime_reach parent
    -- Probe one parent at a time. After ANALYZE a flat join can scan all
    -- project edges at every depth and recheck the owner for each child.
    CROSS JOIN LATERAL (
        SELECT a.target_record_id FROM runtime_runtime_refs a
        WHERE a.project_id=:p AND a.record_id=parent.record_id AND a.read_required
          AND NOT(a.target_record_id=ANY(CAST(:known AS uuid[])))
          AND EXISTS (SELECT 1 FROM runtime_records owner WHERE owner.project_id=:p
            AND owner.record_id=parent.record_id AND owner.execution_input_set_id IS NULL OFFSET 0)
        OFFSET 0
    ) edge
)
SELECT r.project_id,r.record_id,r.record_kind,r.audience,r.execution_run_id,r.execution_input_set_id,r.reference_policy,
    COALESCE((SELECT jsonb_agg(jsonb_build_object(
        'artifact_id',a.artifact_id,'revision_id',a.revision_id,'kind',a.kind))
        FROM runtime_artifact_refs a WHERE a.project_id=r.project_id AND a.record_id=r.record_id AND a.read_required),
        '[]'::jsonb) AS artifact_references,
    COALESCE((SELECT jsonb_agg(jsonb_build_object(
        'record_id',a.target_record_id,'record_kind',a.record_kind))
        FROM runtime_runtime_refs a WHERE a.project_id=r.project_id AND a.record_id=r.record_id
          AND a.read_required AND r.execution_input_set_id IS NULL),
        '[]'::jsonb) AS runtime_references,
    COALESCE((SELECT jsonb_agg(jsonb_build_object(
        'reference',jsonb_build_object('storage_key',a.storage_key,'sha256',a.sha256,
            'byte_length',a.byte_length,'media_type',a.media_type),
        'binding',(SELECT to_jsonb(binding) FROM (
            SELECT {BLOB_COLUMNS} FROM blobs b
            WHERE b.project_id=a.project_id AND b.storage_key=a.storage_key
        ) binding)))
        FROM runtime_blob_refs a WHERE a.project_id=r.project_id AND a.record_id=r.record_id),
        '[]'::jsonb) AS blob_references,
    CASE WHEN r.reference_policy='acquisition-journal/2' THEN '[]'::jsonb ELSE
        COALESCE((SELECT jsonb_agg(to_jsonb(origin)) FROM (
            {sources("l.runtime_record_id=r.record_id")}
        ) origin), '[]'::jsonb) END AS semantic_sources
FROM runtime_reach n CROSS JOIN LATERAL (
    SELECT project_id,record_id,record_kind,audience,execution_run_id,execution_input_set_id,reference_policy
    FROM runtime_records WHERE project_id=:p AND record_id=n.record_id LIMIT 1
) r
WHERE NOT(n.record_id=ANY(CAST(:known AS uuid[])))
"""


def visible_rows(tx, project, reader, sql, **params):
    """Load membership with the first live metadata, including an empty batch.

    The lateral subquery is gated by the member row. A populated invocation
    graph still needs this fresh check before loading mutable provenance.
    """
    if reader is not None and project in reader.roles and not reader.roles[project]:
        raise AccessDenied()
    if reader is None or project in reader.roles:
        yield from query(tx, sql, p=project, **params).mappings()
        return
    statement = f"""
        SELECT m.role AS reader_role, facts.*
        FROM project_members m LEFT JOIN LATERAL (
            SELECT true AS present, data.* FROM ({sql}) data
            WHERE m.actor_id=:actor OFFSET 0
        ) facts ON true WHERE m.project_id=:p AND m.actor_id=:actor"""
    for row in query(tx, statement, p=project, actor=reader.repo.actor_id, **params).mappings():
        reader.roles[project] = dict(role=row["reader_role"])
        if row["present"]:
            yield row
    if project not in reader.roles:
        raise AccessDenied()


def load(tx, project, identities, known, *, reader=None):
    for row in visible_rows(tx, project, reader, SQL, ids=list(identities), known=list(known)):
        for source in row["semantic_sources"]:
            for field in ("runtime_record_id", "input_set_id"):
                source[field] = UUID(source[field])
        yield row
