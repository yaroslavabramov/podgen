"""Run the production queue on a single local project with offline transports."""

from contextlib import contextmanager
from functools import partial
from threading import Thread
from uuid import uuid4

from podgen.episodes.production.journal import ProductionJournal
from podgen.persistence.database import one, query
from podgen.web.auditions import execution
from podgen.web.jobs import AUDITIONS
from podgen.web.jobs.lanes import lane_for
from podgen.web.worker import Worker
from tests.support.delivery import DeliveryDriver


def prepare(store, operator):
    config = operator.config.model_copy(update={"run_id": uuid4()})
    journal = ProductionJournal(store.repo, store.project, config.run_id)
    journal.prepare(config)
    return journal


def enqueue(store, journal, action="run"):
    return store.enqueue(
        uuid4(),
        journal.run_id,
        action,
        {"expected_revision": journal.read()["revision"]},
    )


def local_queue(store, **overrides):
    options = dict(paid=True, previews=True)
    options.update(overrides)
    return DeliveryDriver(
        store.repo.database, store.repo.objects, local=(store.project, store.repo.actor_id), **options
    )


def saved(queue, job):
    lane = lane_for(job)
    with queue.database.read_transaction() as tx:
        return dict(
            one(
                tx,
                f"SELECT * FROM {lane.table} WHERE project_id=:p AND {lane.key}=:id",
                p=job["project_id"],
                id=job[lane.key],
            )
        )


def expire(queue, job):
    lane = lane_for(job)
    with queue.database.transaction() as tx:
        query(
            tx,
            f"""UPDATE {lane.table} SET lease_until=clock_timestamp()-interval '1 second'
            WHERE project_id=:p AND {lane.key}=:id AND claim_token=:token""",
            p=job["project_id"],
            id=job[lane.key],
            token=job["claim_token"],
        )


@contextmanager
def running(worker):
    thread = Thread(target=worker.run)
    thread.start()
    try:
        assert worker.ready.wait(5)
        yield worker
    finally:
        worker.stop()
        thread.join(10)
        assert not thread.is_alive()


def claim_preview(auditions):
    return local_queue(auditions.web).claim(AUDITIONS)


def run_preview(auditions, job, **transports):
    worker = Worker(local_queue(auditions.web), audition_executor=partial(execution.execute, **transports))
    return worker.execute(job)
