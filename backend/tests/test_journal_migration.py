"""A failed offline import preserves the entire original catalog and can be retried."""

import io
import subprocess
from uuid import uuid4

import pytest

from podgen.persistence.database import query
from podgen.persistence.objects import FileObjectStore
from podgen.persistence.private_journal.objects import read
from podgen.persistence.repository import Repository
from podgen.persistence.storage_inventory import verify_restore
from tests.support.migrations import migration_database as migration_database
from tests.support.private_journal_core import prepare_private


def test_wire_import_needs_exact_source_and_survives_removal_of_original(
    migration_database, tmp_path, monkeypatch
):
    db, migrate = migration_database
    migrate("0065_document_index")
    project, actor = uuid4(), uuid4()
    store = FileObjectStore(tmp_path / "store")
    repo = Repository(db, store, actor, purpose="evaluation")
    with db.transaction() as tx:
        query(tx, "INSERT INTO projects(project_id,namespace_kind) VALUES(:p,'tenant')", p=project)
        query(tx, "INSERT INTO project_members VALUES(:p,:a,'owner')", p=project, a=actor)
    prepared = prepare_private(repo, project)
    with db.transaction() as tx:
        query(
            tx,
            """INSERT INTO execution_entries(project_id,run_id,entry_id,revision,commit_key,content_hash,
        checkpoint_kind,operation_id,attempt_id,input_set_id,data)
        VALUES(:p,:r,:entry,1,'source','synthetic','observation',:op,:a,:set,'{}')""",
            p=project,
            r=prepared.run_id,
            entry=prepared.entry_id,
            op=prepared.operation_id,
            a=prepared.attempt_id,
            set=prepared.input_set_id,
        )
    raw = b"\x00\xffsynthetic wire bytes"
    ref = store.put(project, io.BytesIO(raw), "application/octet-stream")
    with db.transaction() as tx:
        query(
            tx,
            """INSERT INTO execution_objects(project_id,sha256,media_type,byte_length,storage_key,first_entry_id)
               VALUES(:p,:sha256,:media_type,:byte_length,:storage_key,:e)""",
            p=project,
            e=prepared.entry_id,
            **ref.model_dump(),
        )
    monkeypatch.setenv("PODGEN_JOURNAL_SOURCE", str(tmp_path / "missing"))
    with pytest.raises(subprocess.CalledProcessError):
        migrate("0066_journal_bytes")
    with db.read_transaction() as tx:
        assert query(tx, "SELECT version_num FROM alembic_version").scalar_one() == "0065_document_index"
        assert query(tx, "SELECT count(*) FROM execution_objects").scalar_one() == 1
    monkeypatch.setenv("PODGEN_JOURNAL_SOURCE", str(store.root))
    migrate("0066_journal_bytes")
    store._path(project, ref.storage_key).unlink()
    with db.read_transaction() as tx:
        assert read(tx, project, ref) == raw
    assert verify_restore(db, store) == dict(objects=1, bytes=len(raw))
