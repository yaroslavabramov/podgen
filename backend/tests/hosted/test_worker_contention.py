"""Real PostgreSQL lock waits across worker slots and lease boundaries."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic, sleep
from uuid import uuid4

import pytest

from podgen.persistence.database import one
from podgen.web.auditions.store import Auditions
from podgen.web.jobs import AUDITIONS, COMMANDS, LeaseLost
from podgen.web.store import WebStore
from podgen.web.worker import Worker, available
from tests.support.web_worker import local_queue, running, saved


@pytest.fixture
def store(repo, scope):
    return WebStore(repo, scope[0])


def preview(store):
    auditions = Auditions(store)
    row = auditions.insert(uuid4(), "test", "s", {}, {"manifest_hash": "m"})
    return auditions.enqueue(row["audition_id"], "m", True, available=lambda tx: True)


def test_readiness_and_admission_follow_scheduler_progress_with_a_live_listener(store, monkeypatch):
    from podgen.web import worker as consumer

    q = local_queue(store)
    scan = q.next_delay
    entered, release = Event(), Event()

    def blocked(capacity):
        entered.set()
        assert release.wait(6)
        return scan(capacity)

    with running(Worker(q)) as worker:
        assert available(store) and available(store, preview=True)
        monkeypatch.setattr(q, "next_delay", blocked)
        worker.changed.set()
        try:
            assert entered.wait(2)
            monkeypatch.setattr(consumer, "monotonic", lambda: monotonic() + q.lease_seconds)
            deadline = monotonic() + 3
            while available(store) or available(store, preview=True):
                assert monotonic() < deadline
                sleep(0.02)
            assert worker.listener.connected.is_set() and not worker.ready.is_set()
        finally:
            release.set()
        assert worker.ready.wait(3)
        assert available(store) and available(store, preview=True)


def test_locked_command_cannot_block_preview_renewal_or_revive_a_dead_lease(store):
    entered, recording, release = Event(), Event(), Event()
    q = local_queue(store, lease_seconds=1)
    command = store.enqueue(uuid4(), uuid4(), "run", {"expected_revision": 0})
    short = preview(store)

    def execute(*args, **kwargs):
        entered.set()
        assert release.wait(6)
        return {"status": "assembled"}

    def audition(*args, **kwargs):
        recording.set()
        assert release.wait(6)
        return {"master": "test"}

    with running(Worker(q, executor=execute, audition_executor=audition)):
        try:
            assert entered.wait(3) and recording.wait(3)
            with q.database.transaction() as tx:
                one(
                    tx,
                    "SELECT 1 FROM web_commands WHERE project_id=:p AND command_id=:id FOR UPDATE",
                    p=store.project,
                    id=command["command_id"],
                )
                assert not release.wait(1.4)
                assert one(
                    tx,
                    """SELECT 1 FROM web_auditions WHERE project_id=:p AND audition_id=:id
                        AND lease_until > clock_timestamp()""",
                    p=store.project,
                    id=short["audition_id"],
                )
        finally:
            release.set()
    q.next_delay({COMMANDS, AUDITIONS})
    assert saved(q, command)["status"] == "interrupted"
    assert saved(q, short)["status"] == "completed"


@pytest.mark.parametrize("operation", ["progress", "completion", "fence"])
def test_row_locked_until_after_expiry_rejects_the_old_owner(store, operation):
    q = local_queue(store, lease_seconds=0.6)
    preview(store)
    job = q.claim(AUDITIONS)

    def apply():
        if operation == "completion":
            return q.finish(job, "completed", result={"master": "late"})
        if operation == "progress":
            return q.progress(job, "recording")
        with q.database.transaction() as tx:
            return q.fence(tx, job)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with q.database.transaction() as tx:
            one(
                tx,
                "SELECT 1 FROM web_auditions WHERE claim_token=:token FOR UPDATE",
                token=job["claim_token"],
            )
            pending = pool.submit(apply)
            # Wait until the statement has actually reached our row. Releasing
            # the lock without a row change does not force PostgreSQL to recheck WHERE.
            deadline = monotonic() + 2
            while not one(
                tx,
                """SELECT 1 FROM pg_stat_activity WHERE datname=current_database()
                   AND pg_backend_pid()=ANY(pg_blocking_pids(pid))""",
            ):
                assert monotonic() < deadline
                sleep(0.01)
            one(
                tx,
                "SELECT pg_sleep(extract(epoch FROM :until-clock_timestamp()) + 0.05)",
                until=job["lease_until"],
            )
        with pytest.raises(LeaseLost):
            pending.result(2)
    unchanged = saved(q, job)
    assert unchanged["status"] == "running" and unchanged["result"] is None
