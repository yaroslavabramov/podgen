"""Private wire bytes are content-addressed rows owned by the checkpoint transaction."""

import hashlib

from podgen.domain.contracts.common import BlobRef
from podgen.domain.errors import ContractError
from podgen.persistence.blob_staging import content_key, verify
from podgen.persistence.database import one

from .contracts import PrivateBytes


def read(tx, project, ref):
    row = one(
        tx,
        """SELECT body FROM execution_objects
        WHERE project_id=:p AND storage_key=:storage_key AND sha256=:sha256
          AND byte_length=:byte_length AND media_type=:media_type""",
        p=project,
        **ref.model_dump(),
    )
    if row is None:
        raise ContractError("private_object_missing")
    verify(row["body"], ref)
    return row["body"]


def prepare(data, project, media_type="application/json"):
    checksum = hashlib.sha256(data).hexdigest()
    ref = BlobRef(
        storage_key=content_key(project, checksum, media_type),
        sha256=checksum,
        byte_length=len(data),
        media_type=media_type,
    )
    return PrivateBytes(ref, data)


def catalog(project, objects):
    """Insert new bytes once. Borrowed slots must already have a matching owner."""
    from .privacy import ALIASES

    if not objects:
        return "", "false AS mismatch, ARRAY[]::text[] AS aliases", {}
    bodies = {}
    for value in objects:
        ref = value.reference
        if isinstance(value, PrivateBytes):
            if ref.storage_key != content_key(project, ref.sha256, ref.media_type):
                raise ContractError("private_object_identity_mismatch")
            bodies[ref] = value.body
        else:
            bodies.setdefault(ref, None)
    params = dict(
        object_sha=[ref.sha256 for ref in bodies],
        object_media=[ref.media_type for ref in bodies],
        object_size=[ref.byte_length for ref in bodies],
        object_key=[ref.storage_key for ref in bodies],
        object_body=list(bodies.values()),
    )
    tables = """
    , claims AS MATERIALIZED (
        SELECT a.entry_id,c.* FROM appended a CROSS JOIN
          unnest(CAST(:object_sha AS text[]),CAST(:object_media AS text[]),
                 CAST(:object_size AS bigint[]),CAST(:object_key AS text[]),CAST(:object_body AS bytea[]))
          AS c(sha256,media_type,byte_length,storage_key,body)
    ), prior AS MATERIALIZED (
        SELECT sha256,media_type,byte_length,storage_key FROM execution_objects
        WHERE project_id=:p AND sha256=ANY(CAST(:object_sha AS text[]))
    ), registered AS (
        INSERT INTO execution_objects(project_id,sha256,media_type,byte_length,storage_key,first_entry_id,body)
        SELECT :p,sha256,media_type,byte_length,storage_key,entry_id,body FROM claims WHERE body IS NOT NULL
        ON CONFLICT DO NOTHING RETURNING sha256,media_type,byte_length,storage_key
    ), fresh AS MATERIALIZED (
        SELECT sha256 FROM registered EXCEPT SELECT sha256 FROM prior
    )
    """
    result = f"""EXISTS(
        SELECT sha256,media_type,byte_length,storage_key FROM claims
        EXCEPT (SELECT * FROM prior UNION ALL SELECT * FROM registered)
    ) AS mismatch, ARRAY({ALIASES}) AS aliases"""
    return tables, result, params
