"""One identity and access policy before storage and at the publication fence."""

from podgen.domain.contracts.common import BlobRef
from podgen.domain.errors import AccessDenied, Conflict

from .blob_access import validate_identity
from .database import json_text, query
from .media_integrity import index_new_audio
from .object_versions import retired
from .project_access import LOCK_MEMBER, WRITE_ROLES

_INSPECT = """
SELECT wanted.sha256,wanted.media_type,m.role,b.storage_key,b.byte_length,
    EXISTS(SELECT 1 FROM protected_byte_hashes c WHERE c.project_id=:p AND c.sha256=wanted.sha256) AS evaluator_only,
    EXISTS(SELECT 1 FROM blob_access_revocations v WHERE v.project_id=:p AND v.sha256=wanted.sha256) AS access_revoked
FROM {batch} AS wanted
LEFT JOIN {member} m ON true
LEFT JOIN blobs b ON b.project_id=:p AND b.sha256=wanted.sha256 AND b.media_type=wanted.media_type
"""


class PrivateBlob(AccessDenied):
    """An evaluator can read these bytes but may not expose them to the project."""


def _checked(repo, rows, *, public_only):
    found = {}
    for row in rows:
        role = repo._require_role(row["role"], write=True)
        validate_identity(
            evaluator_only=row["evaluator_only"],
            access_revoked=row["access_revoked"],
            purpose=repo.purpose,
            role=role,
        )
        if public_only and row["evaluator_only"]:
            raise PrivateBlob()
        if row["storage_key"] is not None:
            found[row["sha256"], row["media_type"]] = BlobRef(
                **{key: row[key] for key in ("storage_key", "sha256", "byte_length", "media_type")}
            )
    return found


def inspect_batch(repo, tx, project, staged, *, public_only=False):
    identities = {(item.sha256, item.media_type) for item in staged}
    sql = _INSPECT.format(
        batch="(SELECT * FROM jsonb_to_recordset(CAST(:identities AS jsonb)) AS t(sha256 text,media_type text))",
        member="(SELECT role FROM project_members WHERE project_id=:p AND actor_id=:actor)",
    )
    rows = query(
        tx,
        sql,
        p=project,
        actor=repo.actor_id,
        identities=json_text([dict(sha256=sha, media_type=media) for sha, media in identities]),
    ).mappings()
    return _checked(repo, rows, public_only=public_only)


def acquire_bindings(repo, tx, project, published, staged, *, versions, public_only=False):
    """Lock the member, inspect winners and register new bytes in one snapshot.

    The transaction rolls back on any failed identity check. A competing
    legacy key must still be verified outside SQL before the receipt commits.
    """
    media, params = index_new_audio(published, staged)
    retirement, bindings = retired(versions)
    inspection = _INSPECT.format(batch="batch", member="member")
    rows = (
        query(
            tx,
            f"""WITH {LOCK_MEMBER}, batch AS MATERIALIZED (
            SELECT * FROM unnest(CAST(:keys AS text[]), CAST(:sha AS text[]),
                CAST(:sizes AS bigint[]), CAST(:types AS text[]))
            AS b(storage_key,sha256,byte_length,media_type)
        ), inspected AS MATERIALIZED ({inspection}),
        added AS (
            INSERT INTO blobs(project_id,storage_key,sha256,byte_length,media_type)
            SELECT :p,b.storage_key,b.sha256,b.byte_length,b.media_type
            FROM batch b JOIN inspected i USING(sha256,media_type)
            WHERE i.storage_key IS NULL AND i.role=ANY(:writers)
            ON CONFLICT DO NOTHING RETURNING *
        ){media}
        SELECT {retirement} AS retired, i.sha256,i.media_type,i.role,i.evaluator_only,i.access_revoked,
            COALESCE(i.storage_key,a.storage_key) AS storage_key,
            COALESCE(i.byte_length,a.byte_length) AS byte_length
        FROM inspected i LEFT JOIN added a USING(sha256,media_type)""",
            actor=repo.actor_id,
            writers=list(WRITE_ROLES),
            p=project,
            keys=[ref.storage_key for ref in published.values()],
            sha=[ref.sha256 for ref in published.values()],
            sizes=[ref.byte_length for ref in published.values()],
            types=[ref.media_type for ref in published.values()],
            **params,
            **bindings,
        )
        .mappings()
        .all()
    )
    checked = _checked(repo, rows, public_only=public_only)
    if rows[0]["retired"]:
        raise Conflict("storage_version_retired")
    return dict(role=rows[0]["role"]), (checked, rows)
