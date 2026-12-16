"""Bounded control records with an exact, ordered set of project dependencies.

The caller supplies a topological ordering of one immutable operation. Only
plain, project-visible records whose dependencies fit that ordering qualify.
A record with an artifact, execution ancestry or outside dependency requires
the general authorization walk. Membership belongs to the caller's transaction.
"""

from .database import json_text

# An earlier dependency must exist with the exact kind. Blob checks include
# withdrawals of aliases, even when the linked storage key itself is unchanged.
CONTROL_SCOPE = """
expected AS MATERIALIZED (
    SELECT record_id,record_kind,position
    FROM jsonb_to_recordset(CAST(:controls AS jsonb))
       AS t(record_id uuid, record_kind text, position int)
), controls AS MATERIALIZED (
    SELECT r.record_id
    FROM expected e JOIN runtime_records r USING(record_id,record_kind)
    WHERE r.project_id=:p AND r.audience='project'
      AND r.execution_input_set_id IS NULL
      AND NOT EXISTS (SELECT FROM semantic_execution_links x
                      WHERE x.project_id=:p AND x.runtime_record_id=e.record_id)
      AND NOT EXISTS (SELECT FROM runtime_artifact_refs a
                      WHERE a.project_id=:p AND a.record_id=e.record_id AND a.read_required)
      AND NOT EXISTS (
        SELECT FROM runtime_runtime_refs d
        WHERE d.project_id=:p AND d.record_id=e.record_id AND d.read_required
          AND NOT EXISTS (SELECT FROM expected p
                          WHERE p.record_id=d.target_record_id AND p.record_kind=d.record_kind
                            AND p.position<e.position))
      AND NOT EXISTS (
        SELECT FROM runtime_blob_refs b
        LEFT JOIN blobs t USING(project_id,storage_key,sha256,byte_length,media_type)
        WHERE b.project_id=:p AND b.record_id=e.record_id AND (
            t.storage_key IS NULL
            OR EXISTS (SELECT FROM protected_byte_hashes h WHERE h.project_id=:p AND h.sha256=b.sha256)
            OR EXISTS (SELECT FROM blob_access_revocations v WHERE v.project_id=:p AND v.sha256=b.sha256)))
), complete AS (
    SELECT (SELECT count(*) FROM controls)=(SELECT count(*) FROM expected) AS allowed
)
"""


def controls(refs):
    if not 1 <= len(refs) <= 64 or len({ref.record_id for ref in refs}) != len(refs):
        raise ValueError("invalid_runtime_control_scope")
    return json_text([dict(ref.model_dump(mode="json"), position=i) for i, ref in enumerate(refs)])
