"""Verify a quiescent restore, including bytes owned only by private execution entries."""

from podgen.domain.contracts.common import BlobRef
from podgen.domain.errors import ContractError

from .database import query

_PAGE = 256


def _page(database, cursor):
    after = "WHERE (project_id,storage_key)>(:project,:key)" if cursor else ""
    params = dict(project=cursor[0], key=cursor[1]) if cursor else {}
    with database.read_transaction() as tx:
        return list(
            query(
                tx,
                f"""SELECT project_id,storage_key,sha256,byte_length,media_type FROM blobs
                {after} ORDER BY project_id,storage_key LIMIT :size""",
                size=_PAGE,
                **params,
            ).mappings()
        )


def _verify_journal(database):
    with database.read_transaction() as tx:
        row = query(
            tx,
            """SELECT count(*),coalesce(sum(byte_length),0),
            bool_or(octet_length(body)<>byte_length OR encode(sha256(body),'hex')<>sha256)
            FROM execution_objects""",
        ).one()
        if row[2]:
            raise ContractError("private_object_integrity_error")
        return row[0], int(row[1])


def verify_restore(database, objects):
    """An operator-only offline check. Return totals only after verifying every reference."""
    cursor = None
    count, size = _verify_journal(database)
    while True:
        rows = _page(database, cursor)
        for row in rows:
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
