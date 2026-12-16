"""The transport owns delivery. The application alone can authorize execution."""

import asyncio
from threading import Event
from uuid import uuid4

import pytest
from procrastinate.jobs import Status
from sqlalchemy.exc import ProgrammingError

from podgen.persistence.database import Database, one, query
from podgen.web.jobs import COMMANDS, JobExecution, delivery, lanes
from podgen.web.worker import Worker
from tests.support.service_roles import migration_database as migration_database
from tests.support.service_roles import restricted_roles as restricted_roles
from tests.support.web_worker import running, saved


def insert(tx, local, *, status="queued", delay=0, operation="run"):
    return one(
        tx,
        """
        INSERT INTO web_commands(project_id,actor_id,command_id,run_id,operation,payload,
                                 fingerprint,available_at,status)
        VALUES(:project,:actor,:id,:run,:operation,'{}','test',now()+:delay*interval '1s',:status)
        RETURNING *""",
        project=local[0],
        actor=local[1],
        id=uuid4(),
        run=uuid4(),
        status=status,
        delay=delay,
        operation=operation,
    )


def test_upgrade_preserves_due_time_and_only_enqueues_pending_work(migration_database):
    db, migrate = migration_database
    migrate("0058_generation")
    local = uuid4(), uuid4()
    with db.transaction() as tx:
        pending = insert(tx, local, delay=3600)
        insert(tx, local, status="succeeded")
    migrate("head")
    with db.transaction() as tx:
        rows = (
            query(
                tx,
                """SELECT c.command_id,j.* FROM procrastinate_jobs j
                           LEFT JOIN web_commands c ON j.id=c.delivery_id""",
            )
            .mappings()
            .all()
        )
        assert len(rows) == 1
        job = rows[0]
        assert job["command_id"] == pending["command_id"]
        assert job["scheduled_at"] == pending["available_at"]
        assert job["lock"] == f"web_commands:{local[0]}" and job["lock_mode"] == "mutex"
        assert job["args"] == {} and job["queue_name"] in lanes.queues(local, COMMANDS, True)
        query(tx, "UPDATE web_commands SET status='cancelled' WHERE command_id=:id", id=pending["command_id"])
        assert not one(tx, "SELECT 1 FROM procrastinate_jobs")
        assert not one(tx, "SELECT 1 FROM procrastinate_events")


def test_task_cannot_escape_rollback_or_be_forged_by_the_api(restricted_roles):
    roles = restricted_roles
    local = uuid4(), uuid4()
    with roles.api.engine.connect() as tx:
        row = insert(tx, local)
        assert row["delivery_id"]
        with roles.owner.transaction() as other:
            assert not one(other, "SELECT 1 FROM procrastinate_jobs")
        tx.rollback()
        with pytest.raises(ProgrammingError, match="permission denied"):
            tx.exec_driver_sql(
                "INSERT INTO procrastinate_jobs(queue_name,task_name) VALUES ('pod_episode','forged')"
            )
    with roles.owner.transaction() as tx:
        assert not one(tx, "SELECT 1 FROM procrastinate_jobs")
        assert not one(tx, "SELECT 1 FROM web_commands")
    with roles.owner.transaction() as tx:
        query(tx, "INSERT INTO projects(project_id,namespace_kind) VALUES(:p,'tenant')", p=local[0])
        query(tx, "INSERT INTO project_members VALUES(:p,:a,'owner')", p=local[0], a=local[1])
    with roles.api.transaction() as tx:
        row = insert(tx, local)
    with roles.worker.read_transaction() as tx:
        role = tx.exec_driver_sql("SELECT current_user").scalar_one()
    # The library opens its own connections under the same restricted role.
    db = Database(roles.worker.engine.url.update_query_dict({"options": f"-crole={role}"}))
    done = Event()
    jobs = JobExecution(db, None, local=local, paid=True)
    try:
        with running(Worker(jobs, executor=lambda *a, **kw: {}, observe=lambda *a: done.set())):
            assert done.wait(6)
        assert saved(jobs, row)["status"] == "succeeded"
        with db.read_transaction() as tx:
            assert not one(tx, "SELECT 1 FROM procrastinate_jobs")
            assert not one(tx, "SELECT 1 FROM procrastinate_workers")
    finally:
        db.engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("started", [False, True])
async def test_crash_redelivers_only_unstarted_work(database, repo, scope, started):
    local = scope[0], repo.actor_id
    jobs = JobExecution(database, repo.objects, local=local, paid=True)
    app, _, _ = delivery.consumers(Worker(jobs))
    manager = app.job_manager
    queues = lanes.queues(local, COMMANDS, True)
    with database.transaction() as tx:
        row = insert(tx, local)
    async with app.open_async():
        worker = await manager.register_worker()
        claimed = await manager.fetch_job(queues, worker)
        assert claimed.id == row["delivery_id"]
        if started:
            job = jobs.start(COMMANDS, claimed.id, worker)
        with database.transaction() as tx:
            query(
                tx,
                "UPDATE procrastinate_workers SET last_heartbeat=now()-interval '5 min' WHERE id=:id",
                id=worker,
            )
        await asyncio.gather(asyncio.to_thread(jobs.recover), asyncio.to_thread(jobs.recover))
        # A late acknowledgement may arrive before the next fetch or after deletion.
        await manager.finish_job(claimed, Status.SUCCEEDED, delete_job=True)
        replacement = await manager.register_worker()
        try:
            current = await manager.fetch_job(queues, replacement)
            if started:
                assert current is None
                assert saved(jobs, job)["status"] == "interrupted"
            else:
                assert current.id == claimed.id and current.attempts == claimed.attempts + 1
                assert jobs.start(COMMANDS, claimed.id, worker) is None
                # The original worker cannot retry or delete the new owner's attempt.
                await manager.retry_job(claimed)
                await manager.finish_job(claimed, Status.SUCCEEDED, delete_job=True)
                recovered = jobs.start(COMMANDS, current.id, replacement)
                assert recovered["command_id"] == row["command_id"]
                jobs.finish(recovered, "succeeded")
                assert jobs.start(COMMANDS, current.id, replacement) is None
                await manager.finish_job(current, Status.SUCCEEDED, delete_job=True)
                assert saved(jobs, row)["status"] == "succeeded"
            await manager.retry_job(claimed)
            with database.read_transaction() as tx:
                assert not one(tx, "SELECT 1 FROM procrastinate_jobs WHERE id=:id", id=claimed.id)
        finally:
            await manager.unregister_worker(replacement)


def test_live_workers_serialize_one_project_even_with_two_slots(database, repo, scope):
    local = scope[0], repo.actor_id
    jobs = JobExecution(database, repo.objects, local=local, paid=True)
    started, release, finished = Event(), Event(), Event()
    calls = []

    def run(_, __, job, **kwargs):
        calls.append(job["command_id"])
        if len(calls) == 1:
            started.set()
            assert release.wait(10)
        else:
            finished.set()
        return {}

    with running(Worker(jobs, command_slots=2, executor=run)):
        with database.transaction() as tx:
            first = insert(tx, local)
            second = insert(tx, local)
        try:
            assert started.wait(5)
            assert not finished.wait(0.3)
            assert saved(jobs, second)["status"] == "queued"
        finally:
            release.set()
        assert finished.wait(5)
    assert calls == [first["command_id"], second["command_id"]]
    assert all(saved(jobs, job)["status"] == "succeeded" for job in (first, second))


def test_acceptance_of_another_episode_does_not_wait_for_production(database, repo, scope):
    local = scope[0], repo.actor_id
    jobs = JobExecution(database, repo.objects, local=local, paid=True)
    entered, release, accepted = Event(), Event(), Event()

    def execute(_, __, job, **kwargs):
        if job["operation"] == "run":
            entered.set()
            assert release.wait(8)
        else:
            accepted.set()
        return {}

    with running(Worker(jobs, executor=execute)):
        with database.transaction() as tx:
            first = insert(tx, local)
        try:
            assert entered.wait(4)
            with database.transaction() as tx:
                other = insert(tx, local, operation="accept")
            assert accepted.wait(3)
            assert saved(jobs, first)["status"] == "running"
        finally:
            release.set()
    assert all(saved(jobs, job)["status"] == "succeeded" for job in (first, other))


def test_failed_acknowledgement_never_reopens_started_work(database, repo, scope):
    from podgen.web.jobs import DeliveryLost
    from tests.support.delivery import DeliveryDriver, acknowledge

    local = scope[0], repo.actor_id
    jobs = DeliveryDriver(database, repo.objects, local=local, paid=True)
    with database.transaction() as tx:
        insert(tx, local)
    job = jobs.claim()
    # The library removed the delivery, but the application failed to commit its result.
    with database.transaction() as tx:
        acknowledge(tx, job["worker_id"], job["delivery_id"])
    with pytest.raises(DeliveryLost):
        jobs.finish(job, "succeeded")
    jobs.recover()
    assert saved(jobs, job)["status"] == "interrupted"
    assert jobs.claim() is None


def test_accept_only_worker_skips_queued_paid_episode(database, repo, scope):
    local = scope[0], repo.actor_id
    jobs = JobExecution(database, repo.objects, local=local)
    with database.transaction() as tx:
        pending = insert(tx, local)
        other = insert(tx, local, operation="accept")
    done = Event()
    with running(Worker(jobs, executor=lambda *a, **kw: {}, observe=lambda *a: done.set())):
        assert done.wait(4)
    assert saved(jobs, other)["status"] == "succeeded"
    assert saved(jobs, pending)["status"] == "queued"


def test_permanent_sql_error_settles_without_retry(database, repo, scope, monkeypatch):
    from time import monotonic, sleep

    local = scope[0], repo.actor_id
    jobs = JobExecution(database, repo.objects, local=local, paid=True)
    with database.transaction() as tx:
        row = insert(tx, local)
    calls = []

    def broken(*args):
        calls.append(args)
        with database.transaction() as tx:
            query(tx, "SELECT no_such_column FROM web_commands")

    monkeypatch.setattr(jobs, "start", broken)
    with running(Worker(jobs)):
        deadline = monotonic() + 5
        while saved(jobs, row)["status"] == "queued":
            assert monotonic() < deadline
            sleep(0.05)
    assert len(calls) == 1
    result = saved(jobs, row)
    assert (result["status"], result["error_code"]) == ("interrupted", "job_admission_failed")


def test_transient_admission_errors_have_a_retry_limit(database, repo, scope, monkeypatch):
    from time import monotonic, sleep

    from sqlalchemy.exc import TimeoutError as PoolTimeout

    local = scope[0], repo.actor_id
    jobs = JobExecution(database, repo.objects, local=local, paid=True)
    with database.transaction() as tx:
        row = insert(tx, local)
    calls = []

    def busy(*args):
        calls.append(args)
        raise PoolTimeout()

    monkeypatch.setattr(jobs, "start", busy)
    with running(Worker(jobs)):
        deadline = monotonic() + 12
        while saved(jobs, row)["status"] == "queued":
            assert monotonic() < deadline
            sleep(0.1)
    assert len(calls) == 4
    assert saved(jobs, row)["error_code"] == "job_admission_failed"


@pytest.mark.asyncio
async def test_same_worker_cannot_acknowledge_a_later_attempt(database, repo, scope):
    local = scope[0], repo.actor_id
    jobs = JobExecution(database, repo.objects, local=local, paid=True)
    app, _, _ = delivery.consumers(Worker(jobs))
    manager = app.job_manager
    queues = lanes.queues(local, COMMANDS, True)
    with database.transaction() as tx:
        row = insert(tx, local)
    async with app.open_async():
        worker = await manager.register_worker()
        try:
            first = await manager.fetch_job(queues, worker)
            await manager.retry_job(first)
            current = await manager.fetch_job(queues, worker)
            assert current.id == first.id == row["delivery_id"]
            await manager.finish_job(first, Status.SUCCEEDED, delete_job=True)
            await manager.retry_job(first)
            job = jobs.start(COMMANDS, current.id, worker)
            jobs.finish(job, "succeeded")
            await manager.finish_job(current, Status.SUCCEEDED, delete_job=True)
        finally:
            await manager.unregister_worker(worker)
