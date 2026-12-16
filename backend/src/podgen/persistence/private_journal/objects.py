"""Complete content-addressed byte staging; metadata is committed with its checkpoint."""

import hashlib
import io
from contextlib import ExitStack

from podgen.domain.contracts.common import BlobRef
from podgen.domain.errors import ContractError
from podgen.persistence.object_versions import publish_object
from podgen.persistence.read_authorization import require_external_boundary

from .contracts import PrivateBytes


def prepare(data, project, media_type="application/json"):
    checksum = hashlib.sha256(data).hexdigest()
    media = hashlib.sha256(media_type.encode()).hexdigest()
    ref = BlobRef(
        storage_key=f"{project}/content-v1/{checksum}/{media}",
        sha256=checksum,
        byte_length=len(data),
        media_type=media_type,
    )
    return PrivateBytes(ref, data)


def upload(repo, project, values):
    require_external_boundary()
    if len(values) > 64:
        raise ContractError("private_object_batch_too_large")
    versions = {}
    with ExitStack() as stack:
        staged = [
            stack.enter_context(
                repo.objects.stage(
                    project,
                    io.BytesIO(value.body),
                    value.reference.media_type,
                    expected_sha256=value.reference.sha256,
                    expected_length=value.reference.byte_length,
                )
            )
            for value in values
        ]
        for value, item in zip(values, staged, strict=True):
            ref = publish_object(repo.objects, project, item, versions)
            if ref != value.reference:
                raise ContractError("private_object_identity_mismatch")
    return versions


def catalog(references):
    """Attach one bounded catalog write to a successful execution entry.

    Read the old and inserted rows explicitly. PostgreSQL snapshot semantics
    hide sibling writes from table scans in the same statement.
    """
    from .privacy import ALIASES

    if not references:
        return "", "false AS mismatch, ARRAY[]::text[] AS aliases", {}
    params = dict(
        object_sha=[ref.sha256 for ref in references],
        object_media=[ref.media_type for ref in references],
        object_size=[ref.byte_length for ref in references],
        object_key=[ref.storage_key for ref in references],
    )
    tables = """
    , claims AS MATERIALIZED (
        SELECT a.entry_id,c.* FROM appended a CROSS JOIN
          unnest(CAST(:object_sha AS text[]),CAST(:object_media AS text[]),
                 CAST(:object_size AS bigint[]),CAST(:object_key AS text[]))
          AS c(sha256,media_type,byte_length,storage_key)
    ), prior AS MATERIALIZED (
        SELECT sha256,media_type,byte_length,storage_key FROM execution_objects
        WHERE project_id=:p AND sha256=ANY(CAST(:object_sha AS text[]))
    ), registered AS (
        INSERT INTO execution_objects(project_id,sha256,media_type,byte_length,storage_key,first_entry_id)
        SELECT :p,sha256,media_type,byte_length,storage_key,entry_id FROM claims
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
