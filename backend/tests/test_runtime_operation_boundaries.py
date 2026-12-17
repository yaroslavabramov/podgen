"""Operation costs, immutable input access and remote I/O phase boundaries."""

import pytest

from podgen.domain.errors import AccessDenied
from podgen.persistence.read_authorization import object_io, read_connection, read_operation
from podgen.runtime.editorial.journal import WritingJournal
from tests.authorization_helpers import withdraw_blob
from tests.support.read_authorization import diamond
from tests.support.runtime_operation_boundaries import RemoteStore


def test_remote_read_has_no_sql_lease_and_reauthorizes_before_returning_bytes(repo, scope):
    project, _ = scope
    root, leaf, blob, _ = diamond(repo, project, depth=2)
    repo.objects = RemoteStore(repo, lambda: withdraw_blob(repo, project, blob))
    with pytest.raises(AccessDenied), read_operation(repo) as operation:
        assert operation is None  # Public operation cannot leak a stale transaction handle.
        repo.get_runtime(project, root)
        repo.read_runtime_blob(project, leaf, blob)
    assert repo._read_authorization.get() is None


def test_remote_io_cannot_invalidate_a_borrowed_sql_connection(repo, scope):
    repo.objects = RemoteStore(repo)
    with read_operation(repo):
        with read_connection(repo):
            with pytest.raises(RuntimeError, match="object_io_inside_metadata_phase"), object_io(repo):
                pytest.fail("remote request must not start")
    assert repo._read_authorization.get() is None


def test_archive_records_are_reused_only_in_the_current_metadata_snapshot(repo, scope, monkeypatch):
    project, _ = scope
    root, leaf, blob, _ = diamond(repo, project, depth=2)
    journal = WritingJournal(repo, project)
    batches, load = [], repo.get_runtime_many

    def read(owner, refs):
        batches.append(tuple(refs))
        return load(owner, refs)

    monkeypatch.setattr(repo, "get_runtime_many", read)
    with journal.read_operation():
        first, _ = journal.read_many([root, leaf])
        first["left"]["record_id"] = "modified_by_reader"
        assert journal.read(root)["left"]["record_id"] != "modified_by_reader"
        assert batches == [(root, leaf)]
        repo.objects = RemoteStore(repo, lambda: withdraw_blob(repo, project, blob))
        with pytest.raises(AccessDenied):
            journal.read_blob(leaf, blob)
        with pytest.raises(AccessDenied):
            journal.read(root)
