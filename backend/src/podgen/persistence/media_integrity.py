"""Publish and restore the immutable audio range index without a second object write."""

from botocore.exceptions import BotoCoreError, ClientError

from podgen.domain.errors import AccessDenied, ContractError

from .blob_access import validate_binding
from .database import one, query
from .media_blocks import BLOCK_BYTES, DIGEST_BYTES, BlockDigests


def register_media(tx, project, rows, checksums):
    # Only rows we actually won get a derivative. A concurrent winner owns its
    # own checksums. Nothing is published before the original blob commits.
    result = query(
        tx,
        """WITH batch AS MATERIALIZED (
            SELECT * FROM unnest(CAST(:keys AS text[]), CAST(:sha AS text[]), CAST(:sizes AS bigint[]),
                                 CAST(:types AS text[]), CAST(:blocks AS bytea[]))
            AS b(storage_key,sha256,byte_length,media_type,hashes)
        ), added AS (
            INSERT INTO blobs(project_id,storage_key,sha256,byte_length,media_type)
            SELECT :p,storage_key,sha256,byte_length,media_type FROM batch
            ON CONFLICT DO NOTHING RETURNING *
        ), derived AS (
            INSERT INTO media_block_hashes(project_id,storage_key,block_bytes,hashes)
            SELECT project_id,storage_key,:size,hashes FROM added JOIN batch USING(storage_key)
            WHERE hashes IS NOT NULL
        ) SELECT * FROM added""",
        p=project,
        size=BLOCK_BYTES,
        keys=[r["storage_key"] for r in rows],
        sha=[r["sha256"] for r in rows],
        sizes=[r["byte_length"] for r in rows],
        types=[r["media_type"] for r in rows],
        blocks=checksums,
    )
    return list(result.mappings())


def _lookup(tx, project, ref):
    row = one(
        tx,
        """SELECT b.sha256,b.byte_length,b.media_type,m.block_bytes,m.hashes
           FROM blobs b LEFT JOIN media_block_hashes m USING(project_id,storage_key)
           WHERE b.project_id=:p AND b.storage_key=:k AND NOT EXISTS (
               SELECT FROM blob_access_revocations v WHERE v.project_id=b.project_id AND v.sha256=b.sha256
           )""",
        p=project,
        k=ref.storage_key,
    )
    validate_binding(ref, row)
    if row["hashes"] is None:
        return None
    count = (ref.byte_length + BLOCK_BYTES - 1) // BLOCK_BYTES
    if row["block_bytes"] != BLOCK_BYTES or len(row["hashes"]) != count * DIGEST_BYTES:
        raise ContractError("blob_integrity_error")
    return row["hashes"]


def verified_stream(repo, project, ref):
    """Complete consumption verifies the full object. The public boundary gets no SDK details."""
    from .read_authorization import object_io
    from .s3_publication import missing

    with object_io(repo):
        try:
            yield from repo.objects.iter_read(project, ref)
        except ClientError as error:
            code = "blob_integrity_error" if missing(error) else "media_storage_unavailable"
            raise ContractError(code) from error
        except BotoCoreError as error:
            raise ContractError("media_storage_unavailable") from error
        except OSError as error:
            raise ContractError("blob_integrity_error") from error


def resolve(repo, project, ref, *, reauthorize):
    """Caller has resolved the exact grant. Legacy objects require one verified full stream."""
    from .read_authorization import read_connection

    with read_connection(repo) as tx:
        stored = _lookup(tx, project, ref)
    if stored is not None:
        return stored
    blocks = BlockDigests()
    for chunk in verified_stream(repo, project, ref):
        blocks.update(chunk)
    reauthorize()
    calculated = blocks.digest()
    with repo.database.transaction() as tx:
        query(
            tx,
            """INSERT INTO media_block_hashes(project_id,storage_key,block_bytes,hashes)
               SELECT :p,:k,:size,:hashes WHERE NOT EXISTS (
                   SELECT FROM blob_access_revocations WHERE project_id=:p AND sha256=:sha
               ) ON CONFLICT DO NOTHING""",
            p=project,
            k=ref.storage_key,
            size=BLOCK_BYTES,
            sha=ref.sha256,
            hashes=calculated,
        )
        stored = _lookup(tx, project, ref)
    if stored is None:
        raise AccessDenied()
    if stored != calculated:
        raise ContractError("blob_integrity_error")
    return stored
