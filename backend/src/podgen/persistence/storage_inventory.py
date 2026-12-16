"""Verify a quiescent restore, including bytes owned only by private execution entries."""

from podgen.domain.contracts.common import BlobRef
from podgen.domain.errors import ContractError

from .database import query

_PAGE = 256
_TABLES = ("blobs", "execution_objects")


def _page(database, cursor):
    # Bound both index walks before merging. The same bytes may have been
    # published by both writers; their descriptors must agree.
    after = "WHERE (project_id,storage_key)>(:project,:key)" if cursor else ""
    scans = " UNION ALL ".join(
        f"""(SELECT project_id,storage_key,sha256,byte_length,media_type FROM {table}
            {after} ORDER BY project_id,storage_key LIMIT :size)"""
        for table in _TABLES
    )
    params = dict(project=cursor[0], key=cursor[1]) if cursor else {}
    with database.read_transaction() as tx:
        return list(
            query(
                tx,
                f"""SELECT project_id,storage_key,MIN(sha256) sha256,MIN(byte_length) byte_length,
                        MIN(media_type) media_type,COUNT(DISTINCT (sha256,byte_length,media_type)) variants
                    FROM ({scans}) inventory
                    GROUP BY project_id,storage_key ORDER BY project_id,storage_key LIMIT :size""",
                size=_PAGE,
                **params,
            ).mappings()
        )


def verify_restore(database, objects):
    """An operator-only offline check. Return totals only after verifying every reference."""
    cursor = None
    count = size = 0
    while True:
        rows = _page(database, cursor)
        for row in rows:
            if row["variants"] != 1:
                raise ContractError("conflicting_restored_object_metadata")
            cursor = row["project_id"], row["storage_key"]
            ref = BlobRef(
                storage_key=row["storage_key"],
                media_type=row["media_type"],
                byte_length=row["byte_length"],
                sha256=row["sha256"],
            )
            # Exhaust the stream so the adapter checks the complete SHA-256.
            for _ in objects.iter_read(row["project_id"], ref):
                pass
            count += 1
            size += ref.byte_length
        if len(rows) < _PAGE:
            return dict(objects=count, bytes=size)
