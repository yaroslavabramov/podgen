"""Publish audio block hashes with the blob and verify their binding at playback."""

from podgen.domain.errors import ContractError

from .blob_access import validate_binding
from .database import one
from .media_blocks import BLOCK_BYTES, DIGEST_BYTES
from .read_authorization import read_connection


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


def audio_hashes(repo, project, ref):
    """Read block metadata in the same snapshot as the exact public grant."""
    with read_connection(repo) as tx:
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
    count = (ref.byte_length + BLOCK_BYTES - 1) // BLOCK_BYTES
    if (
        row["hashes"] is None
        or row["block_bytes"] != BLOCK_BYTES
        or len(row["hashes"]) != count * DIGEST_BYTES
    ):
        raise ContractError("blob_integrity_error")
    return row["hashes"]
