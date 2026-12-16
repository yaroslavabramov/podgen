"""Failures at provider and database boundaries must be safe to resume."""

from uuid import uuid4

import httpx
import pytest
from sqlalchemy import event
from sqlalchemy.exc import DBAPIError

from podgen.audio.http import exchange
from podgen.domain.errors import ContractError
from podgen.episodes.production.audio import render
from podgen.persistence.database import one
from podgen.persistence.session_locks import operation_locks, session_locks
from podgen.runtime.evaluation.reading_workflow import outcome_ref


def test_mismatched_audio_reference_fails_before_any_read_or_delivery():
    progress = dict(writing_run_id=str(uuid4()), outcome_ref=outcome_ref(uuid4()).model_dump(mode="json"))
    with pytest.raises(ContractError, match="episode_audio_outcome_mismatch"):
        render(None, None, progress, None)


@pytest.mark.parametrize("failure", ["acquire", "release"])
def test_database_errors_do_not_leave_a_pooled_lock(database, failure):
    key = str(uuid4())

    def fail(connection, cursor, statement, *_):
        if failure == "acquire" and "pg_try_advisory_lock(" in statement:
            cursor.execute("SELECT pg_advisory_lock(hashtextextended(%s,0))", (key,))
            cursor.execute("SELECT 1/0")
        if failure == "release" and "pg_advisory_unlock(" in statement:
            cursor.execute("SELECT 1/0")

    with database.transaction() as other:
        event.listen(database.engine, "before_cursor_execute", fail)
        try:
            with pytest.raises(DBAPIError), session_locks(database, [key], busy=RuntimeError()):
                assert failure == "release"
        finally:
            event.remove(database.engine, "before_cursor_execute", fail)
        assert one(other, "SELECT pg_try_advisory_xact_lock(hashtextextended(:key,0)) AS ok", key=key)["ok"]


def test_nested_sessions_keep_outer_exclusion_after_partial_conflict(database):
    parent, blocked, child = (str(uuid4()) for _ in range(3))
    attempt = "SELECT pg_try_advisory_xact_lock(hashtextextended(:key,0)) AS ok"
    with database.transaction() as other, operation_locks(database):
        assert one(other, attempt, key=blocked)["ok"]
        with session_locks(database, [parent], busy=RuntimeError()) as owner:
            with (
                pytest.raises(RuntimeError, match="busy"),
                session_locks(database, [child, blocked], busy=RuntimeError("busy")),
            ):
                pytest.fail("The second key belongs to a different session")
            assert one(other, attempt, key=child)["ok"]
            with session_locks(database, [str(uuid4())], busy=RuntimeError()) as nested:
                assert nested is owner
            assert not one(other, attempt, key=parent)["ok"]
        assert one(other, attempt, key=parent)["ok"]


def test_lost_lock_session_cannot_silently_continue_on_another_connection(database):
    with pytest.raises(RuntimeError, match="session_lock_lost"), operation_locks(database):
        with session_locks(database, [str(uuid4())], busy=RuntimeError()) as tx:
            tx.invalidate()
            with pytest.raises(RuntimeError, match="session_lock_lost"):
                with session_locks(database, [str(uuid4())], busy=RuntimeError()):
                    pytest.fail("The parent lock was lost")


@pytest.mark.parametrize("encoding,code", [("gzip", "DecodingError"), ("identity", "ResponseTooLarge")])
def test_audio_exchange_preserves_incomplete_receipt_without_retry(encoding, code):
    calls = []

    class Chunks(httpx.SyncByteStream):
        def __iter__(self):
            yield b"broken"
            yield b" stream"

    def serve(request):
        calls.append(request)
        return httpx.Response(
            200, headers={"content-encoding": encoding, "set-cookie": "hidden"}, stream=Chunks()
        )

    with httpx.Client(transport=httpx.MockTransport(serve)) as client:
        receipt = exchange(
            client, 3, "POST", "https://example.org/test", content=b"test", headers={}, limit=7
        )
    assert not receipt.complete and receipt.status_code == 200 and receipt.error == code
    assert "set-cookie" not in receipt.headers and len(calls) == 1
    if encoding == "identity":
        assert receipt.body == b"broken "
