"""Exercise real overlapping sessions without calling providers."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from types import SimpleNamespace
from uuid import uuid4

import pytest

from podgen.domain.errors import Conflict
from podgen.episodes.production.journal import ProductionJournal
from podgen.persistence.database import one
from podgen.persistence.session_locks import operation_locks
from podgen.research.hosted.journal import ResearchJournal
from podgen.runtime.editorial.journal import WritingJournal
from podgen.sources.acquisition.batch import DOCUMENT_WORKERS
from podgen.sources.acquisition.store import AcquisitionStore
from podgen.web.jobs import JobExecution
from podgen.web.service.status import database_ready
from podgen.web.worker import Worker
from podgen.web_worker_cli import worker_database
from tests.episode_production_support import setup_episode
from tests.support.web_worker import running

from .support import sign_in, workspace


def service(repo, commands=1):
    config = SimpleNamespace(
        hosted=True,
        enable_paid_actions=True,
        enable_paid_previews=True,
        database_url=repo.database.engine.url.update_query_dict({"application_name": f"delivery-{uuid4()}"}),
    )
    return worker_database(config, command_slots=commands, preview_slots=1)


def test_default_worker_shares_one_transport_and_one_idle_application_session(repo, scope):
    db = service(repo)
    try:
        assert db.connection_limit == 5
        queue = JobExecution(db, repo.objects, local=(scope[0], repo.actor_id), paid=True, previews=True)
        with running(Worker(queue)), repo.database.transaction() as tx:
            row = one(
                tx,
                "SELECT count(*) AS n FROM pg_stat_activity WHERE application_name=:name",
                name=db.engine.url.query["application_name"],
            )
            # Only the transport inherits the test-specific application name.
            assert row["n"] == 1
            assert db.engine.pool.checkedin() == 1 and db.engine.pool.checkedout() == 0
    finally:
        db.engine.dispose()


@pytest.mark.parametrize("commands", [1, 2])
def test_worker_can_progress_during_simultaneous_child_corpus_downloads(
    repo, producer, monkeypatch, commands
):
    db = service(repo, commands)
    pool = db.engine.pool
    occupied, release = Barrier(commands + 3, timeout=8), Event()

    def write():
        with db.transaction() as tx:
            assert one(tx, "SELECT 1 AS ok")["ok"]
            occupied.wait()
            assert release.wait(8)

    async def downloads(tenant):
        ready = asyncio.Barrier(DOCUMENT_WORKERS)
        resume = asyncio.Event()

        async def download():
            store = AcquisitionStore(tenant.repo, tenant.project, uuid4())
            with store.lock():
                await ready.wait()
                with pytest.raises(Conflict, match="source_acquisition_busy"), store.lock():
                    pytest.fail("A shared session must not make a lock reentrant")
                if not resume.is_set():
                    write()
                    resume.set()

        await asyncio.gather(*(download() for _ in range(DOCUMENT_WORKERS)))

    def run(tenant, parent):
        worker, project = tenant.repo, tenant.project
        with operation_locks(db, hosted=True), WritingJournal(worker, project).lock(uuid4()):
            if parent is None:
                return write()
            with (
                parent.lock(),
                ResearchJournal(worker, project, uuid4()).lock(),
                ResearchJournal(worker, project, uuid4()).lock(),
            ):
                asyncio.run(downloads(tenant))

    try:
        assert pool.checkedin() == 0
        runs = []
        for _ in range(commands):
            tenant = workspace(db, repo.objects, sign_in(db))
            production, *_ = setup_episode(
                tenant.repo, (tenant.project, None), producer, monkeypatch, enable_browser=False
            )
            parent = ProductionJournal(tenant.repo, tenant.project, production.run_id)
            parent.prepare(production)
            runs.append((tenant, parent))
        # The other two slots handle a preview and acceptance.
        runs.extend((workspace(db, repo.objects, sign_in(db)), None) for _ in range(2))
        with ThreadPoolExecutor(max_workers=len(runs)) as threads:
            futures = [threads.submit(run, *args) for args in runs]
            try:
                occupied.wait()
                assert pool.checkedout() == len(runs)
                with db.transaction() as maintenance:
                    assert one(maintenance, "SELECT 1 AS ok")["ok"]
                    assert pool.checkedout() == db.connection_limit - 1
                    assert database_ready(db)
            finally:
                release.set()
                for task in futures:
                    task.result()
        assert pool.checkedout() == 0
        assert pool.checkedin() == 2
    finally:
        db.engine.dispose()
