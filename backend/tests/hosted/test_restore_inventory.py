"""An offline restore must include private objects and verify content, type and length."""

import io
from uuid import uuid4

import pytest

from podgen.domain.errors import ContractError
from podgen.persistence import storage_inventory
from podgen.persistence.database import query
from tests.support.migrations import migration_database as migration_database
from tests.support.web_storage import separate_stores


def test_inventory_includes_private_objects_and_reads_each_key_once(migration_database, monkeypatch):
    db, _ = migration_database
    project = uuid4()
    with separate_stores(monkeypatch) as (writer, reader):
        refs = [
            writer.put(project, io.BytesIO(data), "application/octet-stream")
            for data in (b"", b"shared", b"private")
        ]
        with db.transaction() as tx:
            for table, members in (("blobs", refs[:2]), ("execution_objects", refs[1:])):
                query(
                    tx,
                    f"""CREATE TABLE {table}(project_id uuid,storage_key text,sha256 text,byte_length bigint,
                        media_type text,PRIMARY KEY(project_id, storage_key))""",
                )
                for ref in members:
                    query(
                        tx,
                        f"INSERT INTO {table} VALUES (:p,:storage_key,:sha256,:byte_length,:media_type)",
                        p=project,
                        **ref.model_dump(),
                    )
        monkeypatch.setattr(storage_inventory, "_PAGE", 2)
        gets = []

        def on_get(**kwargs):
            assert db.engine.pool.checkedout() == 0
            gets.append(1)

        reader.client.meta.events.register("before-call.s3.GetObject", on_get)
        assert storage_inventory.verify_restore(db, reader) == {"objects": 3, "bytes": 13}
        assert len(gets) == 3
        private = refs[-1]
        address = dict(Bucket=writer.bucket, Key=private.storage_key)
        for data, media in [
            (b"changed", private.media_type),
            (b"private", "text/plain"),
            (b"", private.media_type),
        ]:
            writer.client.put_object(**address, Body=data, ContentType=media)
            with pytest.raises(ContractError, match="blob_integrity_error"):
                storage_inventory.verify_restore(db, reader)
        writer.client.delete_object(**address)
        with pytest.raises(ContractError, match="blob_integrity_error"):
            storage_inventory.verify_restore(db, reader)
        writer.client.put_object(**address, Body=b"private", ContentType=private.media_type)
        with db.transaction() as tx:
            query(
                tx,
                "UPDATE execution_objects SET byte_length=0 WHERE storage_key=:key",
                key=refs[1].storage_key,
            )
        with pytest.raises(ContractError, match="conflicting_restored_object_metadata"):
            storage_inventory.verify_restore(db, reader)
