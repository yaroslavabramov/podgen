"""Exercise real overlapping leases without calling any providers."""

from contextlib import ExitStack
from types import SimpleNamespace
from uuid import uuid4

from podgen.episodes.production.journal import ProductionJournal
from podgen.persistence.database import one
from podgen.research.hosted.journal import ResearchJournal
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.sources.acquisition.batch import DOCUMENT_WORKERS
from podgen.sources.acquisition.store import AcquisitionStore
from podgen.web.service.status import database_ready
from podgen.web_worker_cli import worker_database
from tests.episode_production_support import setup_episode

from .support import sign_in, workspace


def test_worker_can_progress_during_simultaneous_child_corpus_downloads(repo, producer, monkeypatch):
    config = SimpleNamespace(
        hosted=True,
        enable_paid_previews=True,
        database_url=repo.database.engine.url,
    )
    database = worker_database(config, command_slots=2, preview_slots=1)
    pool = database.engine.pool
    try:
        assert pool.checkedin() == 0
        tenants = [workspace(database, repo.objects, sign_in(database)) for _ in range(3)]
        with ExitStack() as active:
            for tenant in tenants[:2]:
                worker, project = tenant.repo, tenant.project
                production, *_ = setup_episode(
                    worker, (project, None), producer, monkeypatch, enable_browser=False
                )
                parent = ProductionJournal(worker, project, production.run_id)
                parent.prepare(production)
                active.enter_context(parent.lock())
                active.enter_context(EvaluationJournal(worker, project).lock(uuid4()))
                active.enter_context(ResearchJournal(worker, project, uuid4()).lock())
                active.enter_context(ResearchJournal(worker, project, uuid4()).lock())
                for _ in range(DOCUMENT_WORKERS):
                    active.enter_context(AcquisitionStore(worker, project, uuid4()).lock())
                active.enter_context(database.transaction())
            # The audition and the scheduler can both write while an independent
            # readiness probe borrows the last connection.
            active.enter_context(EvaluationJournal(tenants[2].repo, tenants[2].project).lock(uuid4()))
            active.enter_context(database.transaction())
            scheduler = active.enter_context(database.transaction())
            assert one(scheduler, "SELECT 1 AS ok")["ok"]
            assert database_ready(database)
        assert pool.checkedout() == 0
        assert pool.checkedin() == 5
    finally:
        database.engine.dispose()
