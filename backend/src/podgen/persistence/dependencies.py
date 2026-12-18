"""Collect every record and file a set of roots depends on, without making access decisions."""

from podgen.domain.contracts.common import ArtifactRef, BlobRef, RuntimeRef

from .database import query

# One recursive walk over the required reference edges. Artifacts keep their
# owning project, so a published catalog artifact is reported with its owner.
_SQL = """
WITH RECURSIVE nodes(kind, project_id, id) AS (
    SELECT 'runtime', CAST(:p AS uuid), unnest(CAST(:runtimes AS uuid[]))
    UNION
    SELECT 'artifact', r.project_id, r.revision_id
    FROM artifact_revisions r WHERE r.revision_id=ANY(CAST(:artifacts AS uuid[]))
    UNION
    SELECT edge.kind, edge.project_id, edge.id FROM nodes n CROSS JOIN LATERAL (
        SELECT 'runtime' AS kind, e.project_id, e.target_record_id AS id FROM runtime_runtime_refs e
        WHERE n.kind='runtime' AND e.project_id=n.project_id AND e.record_id=n.id AND e.read_required
        UNION ALL
        SELECT 'artifact', a.project_id, a.revision_id FROM runtime_artifact_refs e
        JOIN artifact_revisions a ON a.revision_id=e.revision_id
        WHERE n.kind='runtime' AND e.project_id=n.project_id AND e.record_id=n.id AND e.read_required
        UNION ALL
        SELECT 'runtime', l.project_id, l.record_id FROM runtime_links l
        WHERE n.kind='artifact' AND l.project_id=n.project_id AND l.revision_id=n.id AND l.read_required
        UNION ALL
        SELECT 'artifact', a.project_id, a.revision_id FROM revision_links l
        JOIN artifact_revisions a ON a.revision_id=l.input_id
        WHERE n.kind='artifact' AND l.consumer_id=n.id
    ) edge
)
SELECT 'artifact' AS kind, a.project_id, a.artifact_id::text AS a, a.revision_id::text AS b, a.kind AS c,
    NULL::bigint AS n, NULL::text AS m
FROM nodes x JOIN artifact_revisions a ON x.kind='artifact' AND a.revision_id=x.id
UNION ALL
SELECT 'runtime', r.project_id, r.record_id::text, r.record_kind, NULL, NULL, NULL
FROM nodes x JOIN runtime_records r ON x.kind='runtime' AND r.project_id=x.project_id AND r.record_id=x.id
UNION ALL
SELECT DISTINCT 'blob', b.project_id, b.storage_key, b.sha256, NULL, b.byte_length, b.media_type
FROM nodes x JOIN runtime_blob_refs b ON x.kind='runtime' AND b.project_id=x.project_id AND b.record_id=x.id
UNION ALL
SELECT DISTINCT 'blob', b.project_id, b.storage_key, b.sha256, NULL, b.byte_length, b.media_type
FROM nodes x JOIN artifact_blobs s ON x.kind='artifact' AND s.project_id=x.project_id AND s.revision_id=x.id
JOIN blobs b ON b.project_id=s.project_id AND b.storage_key=s.storage_key
"""


def dependency_closure(tx, project, roots):
    """Yield (owner project, reference) for the roots and everything they require."""
    rows = query(
        tx,
        _SQL,
        p=project,
        runtimes=[ref.record_id for ref in roots if isinstance(ref, RuntimeRef)],
        artifacts=[ref.revision_id for ref in roots if isinstance(ref, ArtifactRef)],
    ).mappings()
    seen = set()
    for row in rows:
        if row["kind"] == "artifact":
            ref = ArtifactRef(artifact_id=row["a"], revision_id=row["b"], kind=row["c"])
        elif row["kind"] == "runtime":
            ref = RuntimeRef(record_id=row["a"], record_kind=row["b"])
        else:
            ref = BlobRef(storage_key=row["a"], sha256=row["b"], byte_length=row["n"], media_type=row["m"])
        if (row["project_id"], ref) not in seen:
            seen.add((row["project_id"], ref))
            yield row["project_id"], ref
    for ref in roots:
        if isinstance(ref, BlobRef) and (project, ref) not in seen:
            yield project, ref
