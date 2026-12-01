"""Provision the shared voice catalog before serving it. No browser-triggered synthesis."""

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Lock

from dotenv import load_dotenv

from podgen.domain.errors import ContractError
from podgen.episodes.production.providers import audio_transport
from podgen.persistence.database import Database
from podgen.persistence.objects import FileObjectStore
from podgen.persistence.repository import Repository
from podgen.web.casting.samples import VoiceSamples, specification
from podgen.web.casting.voices import VoiceLibrary
from podgen.web.config import WebConfig
from podgen.web.store import WebStore


def provision(
    samples, presets, voices, *, max_cost_usd, transport_factory=audio_transport, workers=3, start_interval=0
):
    unique = {}
    for preset in presets:
        cursor = ""
        for _ in range(20):
            page = voices.list(preset, cursor=cursor)
            for voice in page["items"]:
                key, _, spec = specification(samples.web, preset, voice["id"])
                unique.setdefault(key, (preset, voice["id"], spec.profile.reservation_usd))
            cursor = page["next_cursor"]
            if not cursor:
                break
        else:
            raise ContractError("voice_catalog_pagination_limit")
    saved = samples.rows(list(unique))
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
    return dict(voices=len(unique), reused=len(saved), reservation_usd=str(reservation), results=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--env-file")
    parser.add_argument("--max-cost-usd", required=True, type=Decimal)
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=3)
    args = parser.parse_args()
    if not args.max_cost_usd.is_finite() or args.max_cost_usd < 0:
        parser.error("max-cost-usd must be nonnegative")
    if args.env_file:
        load_dotenv(args.env_file, override=False)
    config = WebConfig.load(args.config)
    repo = Repository(
        Database(config.database_url), FileObjectStore(config.objects), config.actor, purpose="evaluation"
    )
    samples = VoiceSamples(WebStore(repo, config.project))
    voices = VoiceLibrary(authorize=lambda: samples.authorize(write=True))
    try:
        result = provision(
            samples,
            config.presets.values(),
            voices,
            max_cost_usd=args.max_cost_usd,
            workers=args.workers,
            start_interval=7.5,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if any(row["status"] == "failed" for row in result["results"]):
            raise SystemExit(1)
    finally:
        repo.database.engine.dispose()


if __name__ == "__main__":
    main()
