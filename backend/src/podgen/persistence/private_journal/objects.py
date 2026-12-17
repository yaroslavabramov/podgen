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


def store(project, entry, objects):
    """PostgreSQL verifies length and SHA on insert. The first copy owns the bytes."""
    from sqlalchemy import column, select, table
    from sqlalchemy.dialects.postgresql import insert

    bodies = {obj.reference: obj.body for obj in objects if isinstance(obj, PrivateBytes)}
    if not bodies:
        return None
    rows = [
        dict(project_id=project, first_entry_id=entry, **ref.model_dump(), body=body)
        for ref, body in bodies.items()
    ]
    target = table("execution_objects", *(column(key) for key in rows[0]))
    inserted = (
        insert(target)
        .values(rows)
        .on_conflict_do_nothing()
        .returning(target.c.sha256)
        .cte("inserted_objects")
    )
    existing = select(target.c.sha256).where(
        target.c.project_id == project, target.c.sha256 == inserted.c.sha256
    )
    return select(inserted.c.sha256).distinct().where(~existing.exists()).cte("fresh")
