"""Procrastinate owns scheduling, mutual exclusion, wakeups and delivery retries."""

import asyncio

import procrastinate
from procrastinate.worker import Worker
from psycopg.conninfo import make_conninfo
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.exc import TimeoutError as PoolTimeout

from podgen.persistence.database import query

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


def consumers(service):
    jobs = service.queue
    engine = jobs.database.engine
    args, options = engine.dialect.create_connect_args(engine.url)
    options.setdefault("connect_timeout", 5)
    # A blocked transport statement must not stall all lanes and their heartbeats.
    options["options"] = f"{options.get('options', '')} -c lock_timeout=2s -c statement_timeout=5s".strip()
    options.pop("context", None)  # Procrastinate installs its own JSON codecs.
    conninfo = make_conninfo(*args, **options)
    # Each connector call is one atomic SQL function. Admission and provider intents
    # use separate, explicit application transactions.
    app = procrastinate.App(
        connector=procrastinate.PsycopgConnector(
            conninfo=conninfo, min_size=1, max_size=1, kwargs={"autocommit": True}
        )
    )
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
            job = await asyncio.to_thread(jobs.start, lane, context.job.id, context.job.worker_id)
        except SQLAlchemyError as error:
            if transient(error) and context.job.attempts < 3:
                raise lanes.Paused() from error
            await asyncio.to_thread(jobs.reject, lane, context.job.id, context.job.worker_id)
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
    return app, workers, conninfo


def recover(tx, local):
    """Return abandoned deliveries to Procrastinate. Running commands cannot start again."""
    names = [
        name
        for lane in (lanes.COMMANDS, lanes.CONTROL, lanes.AUDITIONS)
        for name in lanes.queues(local, lane, True)
    ]
    query(tx, "SELECT procrastinate_prune_stalled_workers_v1(30)")
    query(
        tx,
        """
        WITH abandoned AS MATERIALIZED (
            SELECT id FROM procrastinate_jobs WHERE status='doing' AND worker_id IS NULL
            AND queue_name=ANY(:names) AND task_name='podgen.deliver'
            LIMIT 32 FOR UPDATE SKIP LOCKED
        ),
        -- An old consumer can still acknowledge its ID after losing its worker.
        -- Reschedule through web_deliver so the replacement has a different ID.
        commands AS (
            UPDATE web_commands SET available_at=clock_timestamp()
            WHERE delivery_id IN (SELECT id FROM abandoned) AND status='queued'
        ), previews AS (
            UPDATE web_auditions SET available_at=clock_timestamp()
            WHERE delivery_id IN (SELECT id FROM abandoned) AND status='queued'
        )
        SELECT procrastinate_finish_job_v1(id,'aborted',true) FROM abandoned
    """,
        names=names,
    )
