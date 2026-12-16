"""Consume Podgen commands and previews outside HTTP processes."""

import argparse
import logging
import signal
from contextlib import ExitStack

from dotenv import load_dotenv

from podgen.domain.errors import ContractError
from podgen.persistence.database import Database
from podgen.persistence.repository import Repository
from podgen.sources.acquisition.batch import DOCUMENT_WORKERS
from podgen.web.config import WebConfig
from podgen.web.jobs import JobExecution
from podgen.web.service import runtime, status
from podgen.web.service.metrics import WorkerMetrics
from podgen.web.storage import open_store
from podgen.web.store import WebStore
from podgen.web.worker import Worker


def prepare_search():
    """Load both pinned networks once before advertising paid episode capacity."""
    from podgen.retrieval import RetrievalUnavailable
    from podgen.retrieval.assets import cache_root
    from podgen.retrieval.onnx_models import models

    try:
        models(str(cache_root()))
    except (RetrievalUnavailable, ImportError, OSError):
        raise ContractError("hosted_search_models_unavailable") from None


def worker_database(config, *, command_slots, preview_slots):
    if not config.hosted:
        return Database(config.database_url)
    # A writing tool can open a child corpus while the episode, writing run
    # and material request each hold an advisory lock. Each concurrent fetch
    # holds another lock. One short transaction must still be able to progress.
    command = 4 + DOCUMENT_WORKERS + 1
    # Preview writing and recording run serially, with one lock and one write.
    preview = 2 if config.enable_paid_previews else 0
    # A single observation can own an advisory lock and commit its receipt.
    control = 2 if command_slots else 0
    # Allow for lease maintenance and a probe. Procrastinate has its own bounded pool.
    limit = command_slots * command + preview_slots * preview + control + 2
    return Database.for_service(config.database_url, "worker", connections=limit)


def build_worker(config, database, objects, *, command_slots, preview_slots):
    local = None
    if not config.hosted:
        repo = Repository(database, objects, config.actor, purpose="evaluation")
        WebStore(repo, config.project).validate_installation()
        local = config.project, config.actor
    queue = JobExecution(
        database,
        objects,
        local=local,
        limits=config.limits,
        paid=config.enable_paid_actions,
        previews=config.enable_paid_previews,
    )
    return Worker(queue, command_slots=command_slots, preview_slots=preview_slots)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    runtime.service_arguments(parser)
    parser.add_argument("--command-slots", type=int, default=1)
    parser.add_argument("--preview-slots", type=int, default=1)
    args = parser.parse_args()
    with runtime.command_guard("service startup"):
        if args.env_file:
            load_dotenv(args.env_file, override=False)
        run(args)


def run(args):
    config = WebConfig.load(
        args.config,
        enable_paid_actions=args.enable_paid_actions,
        enable_paid_previews=args.enable_paid_previews,
        worker=True,
    )
    if config.hosted:
        runtime.configure_logging()
    else:
        logging.basicConfig(level=logging.INFO)
    database = worker_database(config, command_slots=args.command_slots, preview_slots=args.preview_slots)
    with ExitStack() as stack:
        stack.callback(database.engine.dispose)
        objects = open_store(config.objects)
        stack.callback(objects.close)
        worker = build_worker(
            config, database, objects, command_slots=args.command_slots, preview_slots=args.preview_slots
        )
        if config.hosted:
            runtime.validate_services(database, objects)
            if config.enable_paid_actions and args.command_slots:
                prepare_search()
            metrics = WorkerMetrics(worker)
            stack.callback(metrics.close)
            worker.observe = metrics.observe
            health = status.application(
                metrics, alive=lambda: not worker.stopping.is_set(), ready=worker.ready.is_set
            )
            stack.enter_context(status.listen(health, args.status_host, args.status_port))
        for signum in (signal.SIGINT, signal.SIGTERM):
            signal.signal(signum, lambda *_: worker.stop())
        worker.run()


if __name__ == "__main__":
    main()
