"""Publish and restore the immutable audio range index without a second object write."""

from contextlib import contextmanager
from threading import BoundedSemaphore

from botocore.exceptions import BotoCoreError, ClientError

from podgen.domain.errors import AccessDenied, ContractError

from .blob_access import validate_binding
from .database import one, query
from .media_blocks import BLOCK_BYTES, DIGEST_BYTES, BlockDigests
from .session_locks import session_locks

# A cold derivation holds one autocommit session lock, just like the production
# journal. Bound admissions before checking out connections so waiting consumers
# cannot exhaust the pool needed to recheck permissions.
CONCURRENT_MEDIA_DERIVATIONS = 2
_BUILDERS = BoundedSemaphore(CONCURRENT_MEDIA_DERIVATIONS)


@contextmanager
def media_derivation(repo, key):
    """Hold one per-object lock across a cold fetch, without holding a SQL snapshot."""
    with _BUILDERS, session_locks(repo.database, [key], busy=None) as lease:
        yield lease


def index_new_audio(published, staged):
    """Attach block hashes only for audio keys won by this INSERT."""
    audio = {
        published[item.sha256, item.media_type].storage_key: item.block_hashes
        for item in staged
        if item.block_hashes is not None
    }
    if not audio:
        return "", {}
    return (
        """, derived AS (
        INSERT INTO media_block_hashes(project_id,storage_key,block_bytes,hashes)
        SELECT project_id,storage_key,:size,hashes FROM added
        JOIN unnest(CAST(:audio_keys AS text[]), CAST(:blocks AS bytea[]))
            AS media(storage_key,hashes) USING(storage_key)
    )""",
        dict(size=BLOCK_BYTES, audio_keys=list(audio), blocks=list(audio.values())),
    )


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


def cached_hashes(repo, project, ref):
    """Read metadata in the same snapshot as the exact public grant."""
    from .read_authorization import read_connection

    with read_connection(repo) as tx:
        return _lookup(tx, project, ref)


def restore_hashes(repo, project, ref, *, reauthorize):
    """Legacy objects require one verified full stream outside the grant snapshot."""
    # Existing installations may receive concurrent first seeks. The second
    # reader can reuse the first full verification after rechecking its grant.
    with media_derivation(repo, f"blocks:{project}:{ref.storage_key}") as tx:
        reauthorize()
        stored = _lookup(tx, project, ref)
        if stored is not None:
            return stored
        blocks = BlockDigests()
        for chunk in verified_stream(repo, project, ref):
            blocks.update(chunk)
        reauthorize()
        calculated = blocks.digest()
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
