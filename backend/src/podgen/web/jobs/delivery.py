"""Procrastinate owns scheduling, mutual exclusion, wakeups and delivery retries."""

import asyncio

import procrastinate
from procrastinate.worker import Worker
from psycopg.conninfo import make_conninfo
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.exc import TimeoutError as PoolTimeout

from . import lanes


def transient(error):
    if isinstance(error, PoolTimeout):
        return True
    if not isinstance(error, DBAPIError):
        return False
    code = getattr(error.orig, "sqlstate", None) or ""
    return (
        error.connection_invalidated
        or code.startswith("08")
        or code
        in {
            "40001",
            "40P01",
            "55P03",
            "53300",
            "57P01",
            "57P02",
            "57P03",
        }
    )


def application(database):
    engine = database.engine
    args, options = engine.dialect.create_connect_args(engine.url)
    options.setdefault("connect_timeout", 5)
    # A blocked transport statement must not stall all lanes and their heartbeats.
    options["options"] = f"{options.get('options', '')} -c lock_timeout=2s -c statement_timeout=5s".strip()
    options.pop("context", None)  # Procrastinate installs its own JSON codecs.
    conninfo = make_conninfo(*args, **options)
    # Each connector call is one atomic SQL function. Admission and provider intents
    # use separate, explicit application transactions.
    return procrastinate.App(
        connector=procrastinate.PsycopgConnector(
            conninfo=conninfo, min_size=1, max_size=1, kwargs={"autocommit": True}
        )
    )


def consumers(service):
    jobs = service.queue
    app = application(jobs.database)
    routes = {lane: lanes.queues(jobs.local, lane, jobs.paid) for lane in service.slots}
    by_queue = {name: lane for lane, names in routes.items() for name in names}

    @app.task(
        name="podgen.deliver",
        pass_context=True,
        retry=procrastinate.RetryStrategy(wait=2, retry_exceptions=(lanes.Paused,)),
    )
    async def deliver(context):
        lane = by_queue[context.job.queue]
        try:
            job = await asyncio.to_thread(jobs.start, lane, context.job.id)
        except SQLAlchemyError as error:
            if transient(error) and context.job.attempts < 3:
                raise lanes.Paused() from error
            await asyncio.to_thread(jobs.reject, lane, context.job.id)
            raise
        if job:
            service.active[lane] += 1
            try:
                await asyncio.to_thread(service.execute, job)
            finally:
                service.active[lane] -= 1

    workers = [
        Worker(
            app,
            queues=names,
            concurrency=service.slots[lane],
            name=lane.kind,
            install_signal_handlers=False,
            delete_jobs="always",
            listen_notify=False,
            fetch_job_polling_interval=1,
            abort_job_polling_interval=30,
        )
        for lane, names in routes.items()
    ]
    return app, workers


STALLED_SECONDS = 30


async def abort_stalled(app, local):
    """Abort deliveries of workers without a recent heartbeat and release their project mutex."""
    manager = app.job_manager
    await manager.prune_stalled_workers(STALLED_SECONDS)
    names = {
        name
        for lane in (lanes.COMMANDS, lanes.CONTROL, lanes.AUDITIONS)
        for name in lanes.queues(local, lane, True)
    }
    stalled = await manager.get_stalled_jobs(
        task_name="podgen.deliver", seconds_since_heartbeat=STALLED_SECONDS
    )
    for job in stalled:
        if job.queue in names:
            await manager.finish_job_by_id_async(job.id, procrastinate.jobs.Status.ABORTED, delete_job=True)
