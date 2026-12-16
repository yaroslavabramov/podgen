"""Provision the shared voice catalog before serving it. No browser-triggered synthesis."""

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from decimal import Decimal
from itertools import batched
from threading import Lock

from dotenv import load_dotenv

from podgen.domain.errors import ContractError
from podgen.episodes.production.providers import audio_transport
from podgen.persistence.database import Database
from podgen.persistence.repository import Repository
from podgen.web.casting import catalog
from podgen.web.casting.samples import VoiceSamples, specification
from podgen.web.casting.voices import VoiceLibrary
from podgen.web.config import WebConfig
from podgen.web.service import runtime
from podgen.web.storage import S3Storage, open_store
from podgen.web.store import WebStore


def provision(
    samples,
    presets,
    voices,
    *,
    max_cost_usd,
    transport_factory=audio_transport,
    workers=3,
    start_interval=0,
    publish_catalog=False,
):
    if samples.web.hosted:
        raise ContractError("operator_installation_required")
    if publish_catalog:
        with samples.web.repo.database.read_transaction() as tx:
            catalog.require_operator(samples.web, tx)
    unique, publications = {}, {}
    for preset in presets:
        cursor = ""
        for _ in range(20):
            page = voices.list(preset, cursor=cursor)
            for voice in page["items"]:
                key, _, spec = specification(samples.web, preset, voice["id"])
                unique.setdefault(key, (preset, voice["id"], spec.profile.reservation_usd))
                if publish_catalog:
                    publications.setdefault(key, (preset, voice))
            cursor = page["next_cursor"]
            if not cursor:
                break
        else:
            raise ContractError("voice_catalog_pagination_limit")
    if publish_catalog:
        skipped = catalog.excluded(samples.web, publications)
        for key in skipped:
            del publications[key], unique[key]
    saved = {key for batch in batched(unique, 100) for key in samples.rows(batch)}
    pending = [row for key, row in unique.items() if key not in saved]
    reservation = sum((Decimal(row[2]) for row in pending), Decimal(0))
    if reservation > Decimal(max_cost_usd):
        raise ContractError("voice_catalog_batch_exceeds_spending_limit")

    gate, last_start = Lock(), [0.0]

    def build(row):
        # Pace before admission, so authorization remains fresh after the wait.
        with gate:
            time.sleep(max(0, last_start[0] + start_interval - time.monotonic()))
            last_start[0] = time.monotonic()
        preset, voice, _ = row
        try:
            result = samples.ensure(preset, voice, transport_factory())
            return dict(voice_id=voice, **result)
        except ContractError as error:
            return dict(voice_id=voice, status="failed", error=error.code)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(build, pending))
    summary = dict(voices=len(unique), reused=len(saved), reservation_usd=str(reservation), results=results)
    if publish_catalog:
        summary["withdrawn"] = sorted(skipped)
    if publish_catalog and not any(row["status"] == "failed" for row in results):
        catalog.publish(samples.web, publications)
        summary["published"] = [dict(voice_id=v["id"], sample_key=k) for k, (_, v) in publications.items()]
    return summary


@runtime.command_guard("voice catalog")
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--env-file")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--publish-catalog", action="store_true", help="Release to hosted workspaces")
    mode.add_argument("--revoke", metavar="SAMPLE_KEY", help="Permanently withdraw a published sample")
    parser.add_argument("--max-cost-usd", type=Decimal)
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=3)
    args = parser.parse_args()
    if args.revoke is None and (
        args.max_cost_usd is None or not args.max_cost_usd.is_finite() or args.max_cost_usd < 0
    ):
        parser.error("preparation requires a nonnegative --max-cost-usd")
    if args.env_file:
        load_dotenv(args.env_file, override=False)
    config = WebConfig.load(args.config, worker=True)
    if config.hosted or not config.project or not config.actor:
        parser.error("an operator project and actor are required")
    if args.publish_catalog and not isinstance(config.objects, S3Storage):
        parser.error("--publish-catalog requires the shared S3 bucket")
    with ExitStack() as cleanup:
        database = Database(config.database_url, hide_parameters=True)
        cleanup.callback(database.engine.dispose)
        # Withdrawal is a database operation. It must work during a storage outage.
        objects = None
        if args.revoke is None:
            objects = open_store(config.objects)
            cleanup.callback(objects.close)
        repo = Repository(database, objects, config.actor, purpose="evaluation")
        web = WebStore(repo, config.project)
        web.validate_installation()
        if args.revoke is not None:
            catalog.revoke(web, args.revoke)
            print(json.dumps(dict(revoked=args.revoke)))
            return
        samples = VoiceSamples(web)
        voices = VoiceLibrary(authorize=lambda: samples.authorize(write=True))
        result = provision(
            samples,
            config.presets.values(),
            voices,
            max_cost_usd=args.max_cost_usd,
            workers=args.workers,
            start_interval=7.5,
            publish_catalog=args.publish_catalog,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if any(row["status"] == "failed" for row in result["results"]):
            raise SystemExit(1)


if __name__ == "__main__":
    runtime.configure_logging()
    main()
