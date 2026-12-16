"""Consume Podgen commands and previews outside HTTP processes."""

import argparse
import logging
import signal
from contextlib import ExitStack

from dotenv import load_dotenv

from podgen.persistence.database import Database
from podgen.persistence.repository import Repository
from podgen.web.config import WebConfig
from podgen.web.funding import Funding
from podgen.web.jobs import Queue
from podgen.web.storage import open_store
from podgen.web.store import WebStore
from podgen.web.worker import Worker


def build_worker(config, database, objects, *, command_slots, preview_slots):
    local, funding = None, None
    if config.hosted:
        funding = Funding(config.funding)
    else:
        repo = Repository(database, objects, config.actor, purpose="evaluation")
        WebStore(repo, config.project).validate_installation()
        local = config.project, config.actor
    queue = Queue(
        database,
        objects,
        local=local,
        funding=funding,
        paid=config.enable_paid_actions,
        previews=config.enable_paid_previews,
    )
    return Worker(queue, command_slots=command_slots, preview_slots=preview_slots)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--env-file")
    parser.add_argument("--enable-paid-actions", action="store_true")
    parser.add_argument("--enable-paid-previews", action="store_true")
    parser.add_argument("--command-slots", type=int, default=1)
    parser.add_argument("--preview-slots", type=int, default=1)
    args = parser.parse_args()
    if args.env_file:
        load_dotenv(args.env_file, override=False)
    config = WebConfig.load(
        args.config,
        enable_paid_actions=args.enable_paid_actions,
        enable_paid_previews=args.enable_paid_previews,
        worker=True,
    )
    logging.basicConfig(level=logging.INFO)
    with ExitStack() as stack:
        database = Database(config.database_url)
        stack.callback(database.engine.dispose)
        objects = open_store(config.objects)
        stack.callback(objects.close)
        worker = build_worker(
            config, database, objects, command_slots=args.command_slots, preview_slots=args.preview_slots
        )
        for signum in (signal.SIGINT, signal.SIGTERM):
            signal.signal(signum, lambda *_: worker.stop())
        worker.run()


if __name__ == "__main__":
    main()
