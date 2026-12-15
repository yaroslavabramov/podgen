"""Evaluation publication uses one authorization DAG check and serializes with source withdrawal."""

import io
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Barrier, Event
from uuid import uuid4

import pytest
from psycopg.errors import SerializationFailure
from sqlalchemy import event
from sqlalchemy.exc import OperationalError

from podgen.domain.errors import AccessDenied
from podgen.persistence import archive_authorization
from podgen.persistence.database import query
from podgen.research.hosted.journal import ResearchJournal
from podgen.runtime.evaluation.journal import EvaluationJournal
from tests.authorization_helpers import withdraw_blob
from tests.support.read_authorization import diamond


def test_concurrent_publications_preserve_distinct_records_and_idempotent_replays(repo, scope):
    journal = ResearchJournal(repo, scope[0], uuid4())
    ready = Barrier(8)

    def publish(index):
        ready.wait(timeout=10)
        key = str(index % 4)
        return journal.put(key, dict(value=key))

    with ThreadPoolExecutor(max_workers=8) as pool:
        saved = list(pool.map(publish, range(8)))
    assert saved[:4] == saved[4:]
    expected = {str(i): dict(value=str(i)) for i in range(4)}
    assert journal.get_many(expected) == expected


def test_repeated_callback_failure_rolls_back_and_releases_connection_before_backoff(
    repo, scope, monkeypatch
):
    writes, waits = [], []

    def fail(tx):
        writes.append(1)
        query(tx, "DO $$ BEGIN RAISE EXCEPTION 'retry' USING ERRCODE='40001'; END $$")

    def wait(delay):
        assert repo.database.engine.pool.checkedout() == 0
        waits.append(delay)

    monkeypatch.setattr(archive_authorization, "sleep", wait)
    with pytest.raises(OperationalError):
        archive_authorization.archive_write(repo, scope[0], fail)
    assert len(writes) == 3 and len(waits) == 2


def test_post_commit_error_cannot_repeat_publication(repo, scope, monkeypatch):
    journal = ResearchJournal(repo, scope[0], uuid4())
    transaction = repo.database.snapshot_transaction
    commits = []

    @contextmanager
    def ambiguous_commit():
        with transaction() as tx:
            yield tx
        commits.append(1)
        raise OperationalError(None, None, SerializationFailure("connection lost after commit"))

    with monkeypatch.context() as patch:
        patch.setattr(repo.database, "snapshot_transaction", ambiguous_commit)
        with pytest.raises(OperationalError):
            journal.put("result", dict(value="recorded"))
    assert len(commits) == 1
    assert journal.get("result") == dict(value="recorded")


def test_journal_record_checks_diamond_once_in_its_publication_transaction(repo, scope):
    project, _ = scope
    root, _, _, nodes = diamond(repo, project)
    fetched = []

    def record(conn, cursor, statement, parameters, context, many):
        if "SELECT * FROM runtime_records WHERE" in statement:
            fetched.append(parameters)

    event.listen(repo.database.engine, "before_cursor_execute", record)
    try:
        ref = EvaluationJournal(repo, project).record(dict(basis=root.model_dump(mode="json")))
        assert len(fetched) <= len(nodes) + 1
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", record)
    assert repo.get_runtime(project, ref)


def test_withdrawal_waits_for_archive_publication_then_closes_new_derived_bytes(repo, scope, monkeypatch):
    from podgen.persistence.scope import ScopeAccess

    project, _ = scope
    root, leaf, source_blob, _ = diamond(repo, project, depth=2)
    new_body = b"SYNTHETIC newly archived derivative"
    new_blob = repo.save_blob(project, io.BytesIO(new_body), "text/plain")
    reached = Event()
    revoking = Event()
    original = ScopeAccess.runtime
    paused = False

    def pause(self, tx, project_id, ref):
        nonlocal paused
        result = original(self, tx, project_id, ref)
        if ref == leaf and not paused:
            paused = True
            reached.set()
            assert revoking.wait(10)
        return result

    monkeypatch.setattr(ScopeAccess, "runtime", pause)

    def revoke():
        assert reached.wait(10)
        revoking.set()
        withdraw_blob(repo, project, source_blob)

    journal = EvaluationJournal(repo, project)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(revoke)
        saved = journal.record(
            dict(basis=root.model_dump(mode="json"), blob=new_blob.model_dump(mode="json"))
        )
        future.result(timeout=15)
    with pytest.raises(AccessDenied):
        journal.read(saved)
    with pytest.raises(AccessDenied):
        repo.save_blob(project, io.BytesIO(new_body), "text/plain")
    with pytest.raises(AccessDenied):
        journal.record(dict(basis=root.model_dump(mode="json")))
