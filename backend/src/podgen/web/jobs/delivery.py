"""Procrastinate owns scheduling, mutual exclusion, wakeups and delivery retries."""

import asyncio

import procrastinate
from procrastinate.worker import Worker
from psycopg.conninfo import make_conninfo
from sqlalchemy.exc import SQLAlchemyError

from podgen.persistence.database import query

from . import lanes


class AdmissionBusy(Exception):
    """A short lock conflict before any execution started."""


class AdmissionRetry(procrastinate.BaseRetryStrategy):
    def get_retry_decision(self, *, exception, job):
        if isinstance(exception, lanes.Paused):
            return procrastinate.RetryDecision(retry_in={"seconds": 15})
        if isinstance(exception, AdmissionBusy):
            return procrastinate.RetryDecision(retry_in={"seconds": min(1 + job.attempts, 30)})
        return None


def consumers(service):
    jobs = service.queue
    engine = jobs.database.engine
    args, options = engine.dialect.create_connect_args(engine.url)
    options.setdefault("connect_timeout", 5)
    options.pop("context", None)  # Procrastinate installs its own JSON codecs.
    app = procrastinate.App(
        connector=procrastinate.PsycopgConnector(
            conninfo=make_conninfo(*args, **options),
            min_size=1,
            max_size=len(service.slots) + 1,
        )
    )
    routes = {lane: lanes.queues(jobs.local, lane, jobs.paid) for lane in service.slots}
    by_queue = {name: lane for lane, names in routes.items() for name in names}

    @app.task(name="podgen.deliver", pass_context=True, retry=AdmissionRetry())
    async def deliver(context):
        lane = by_queue[context.job.queue]
        try:
            job = await asyncio.to_thread(jobs.start, lane, context.job.id)
        except SQLAlchemyError:
            # The domain transition is conditional on the exact, still queued delivery.
            # Even an ambiguous commit cannot cause a second start.
            raise AdmissionBusy() from None
        if job:
            service.active[context.job.id] = (lane, job)
            try:
                await asyncio.to_thread(service.execute, job)
            finally:
                del service.active[context.job.id]

    workers = [
        Worker(
            app,
            queues=names,
            concurrency=service.slots[lane],
            name=lane.kind,
            install_signal_handlers=False,
            delete_jobs="always",
            fetch_job_polling_interval=1 if lane == lanes.CONTROL else 2,
            abort_job_polling_interval=30,
        )
        for lane, names in routes.items()
    ]
    return app, workers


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
        )
        SELECT procrastinate_retry_job_v2(id,now(),NULL,NULL,NULL) FROM abandoned
    """,
        names=names,
    )
