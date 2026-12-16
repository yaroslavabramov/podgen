"""Real PostgreSQL lock waits across worker slots and delivery boundaries."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic, sleep
from uuid import uuid4

import pytest

from podgen.persistence.database import one
from podgen.web.auditions.store import Auditions
from podgen.web.jobs import AUDITIONS, COMMANDS, DeliveryLost
from podgen.web.store import WebStore
from podgen.web.worker import Worker
from tests.support.web_worker import local_queue, running, saved


@pytest.fixture
def store(repo, scope):
    return WebStore(repo, scope[0])


def preview(store):
    auditions = Auditions(store)
    row = auditions.insert(uuid4(), "test", "s", {}, {"manifest_hash": "m"})
    return auditions.enqueue(row["audition_id"], "m", True, available=lambda tx: True)


def test_locked_command_does_not_block_preview_completion(store):
    entered, recording, release = Event(), Event(), Event()
    q = local_queue(store)
    command = store.enqueue(uuid4(), uuid4(), "run", {"expected_revision": 0})
    short = preview(store)

    def execute(*args, **kwargs):
        entered.set()
        assert release.wait(6)
        return {"status": "assembled"}

    def audition(*args, **kwargs):
        recording.set()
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
                deadline = monotonic() + 3
                while saved(q, short)["status"] != "completed":
                    assert monotonic() < deadline
                    sleep(0.01)
        finally:
            release.set()
    assert saved(q, command)["status"] == "succeeded"
    assert saved(q, short)["status"] == "completed"


@pytest.mark.parametrize("operation", ["progress", "completion", "fence"])
def test_owner_cannot_publish_after_delivery_is_taken_away(store, operation):
    q = local_queue(store)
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
                "SELECT 1 FROM procrastinate_jobs WHERE id=:id FOR UPDATE",
                id=job["delivery_id"],
            )
            pending = pool.submit(apply)
            # Withdraw the native worker while the writer waits for the delivery row.
            deadline = monotonic() + 2
            while not one(
                tx,
                """SELECT 1 FROM pg_stat_activity WHERE datname=current_database()
                   AND pg_backend_pid()=ANY(pg_blocking_pids(pid))""",
            ):
                assert monotonic() < deadline
                sleep(0.01)
            one(tx, "SELECT procrastinate_unregister_worker_v1(:worker)", worker=job["worker_id"])
        with pytest.raises(DeliveryLost):
            pending.result(2)
    unchanged = saved(q, job)
    assert unchanged["status"] == "running" and unchanged["result"] is None


def test_acceptance_can_finish_during_another_workspaces_production(database, repo):
    from podgen.persistence.database import query
    from podgen.web.jobs import CONTROL
    from tests.support.delivery import DeliveryDriver

    from .generation_support import policy
    from .queue_support import isolate_queue
    from .support import sign_in, workspace

    def enqueue(tenant, operation):
        with database.transaction() as tx:
            query(
                tx,
                """INSERT INTO web_commands(project_id,command_id,actor_id,run_id,operation,
                        payload,fingerprint,initiator_id,grant_revision)
                VALUES (:p,:id,:actor,:run,:op,'{}','fixture',:owner,:revision)""",
                p=tenant.project,
                id=uuid4(),
                actor=tenant.repo.actor_id,
                run=uuid4(),
                op=operation,
                owner=tenant.initiator_id,
                revision=tenant.grant_revision,
            )

    generating, accepted, release = Event(), Event(), Event()

    def execute(repo, project, job, **kwargs):
        if job["operation"] == "run":
            generating.set()
            assert release.wait(8)
        return dict(status="accepted" if job["operation"] == "accept" else "assembled")

    def observe(job, result, elapsed):
        if job["operation"] == "accept" and job["kind"] == CONTROL.kind and result["status"] == "succeeded":
            accepted.set()

    queue = DeliveryDriver(database, repo.objects, paid=True, limits=policy())
    first, second = (workspace(database, repo.objects, sign_in(database)) for _ in range(2))
    with isolate_queue(database), running(Worker(queue, executor=execute, observe=observe)) as worker:
        try:
            enqueue(first, "run")
            assert generating.wait(3)
            enqueue(second, "accept")
            assert accepted.wait(3)
            assert worker.occupied(COMMANDS) == 1
        finally:
            release.set()
