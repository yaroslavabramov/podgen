"""Read-only whole HTTP operation probe. No provider calls or generation; optional immutable waveform derivation."""

import argparse
import json
import time
import tracemalloc
import wave
from pathlib import Path
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import event

from podgen.web.app import create_app
from podgen.web.config import WebConfig


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--episode", action="append", type=UUID, default=[])
    parser.add_argument("--media", action="store_true", help="Build or reuse the immutable waveform twice")
    args = parser.parse_args()
    app = create_app(WebConfig.load(args.config), start_worker=False)
    store = app.state.store
    results = []
    with TestClient(app) as client:
        client.get("/api/session").raise_for_status()

        def measure(path, headers=None):
            statements = []
            reads = []
            pcm_reads = []
            original_frames = wave.Wave_read.readframes

            def frames(reader, count):
                data = original_frames(reader, count)
                pcm_reads.append(len(data))
                return data

            wave.Wave_read.readframes = frames
            original = store.repo.objects.read

            def read(project, ref):
                value = original(project, ref)
                reads.append(len(value))
                return value

            def query(conn, cursor, statement, parameters, context, many):
                statements.append(statement)

            store.repo.objects.read = read
            event.listen(store.repo.database.engine, "before_cursor_execute", query)
            tracemalloc.start()
            start = time.perf_counter()
            try:
                response = client.get(path, headers=headers)
                value = dict(
                    path=path,
                    status=response.status_code,
                    elapsed_seconds=round(time.perf_counter() - start, 4),
                    sql_statements=len(statements),
                    response_bytes=len(response.content),
                    object_reads=len(reads),
                    object_bytes_read=sum(reads),
                    pcm_bytes_read=sum(pcm_reads),
                    python_peak_bytes=tracemalloc.get_traced_memory()[1],
                )
            finally:
                wave.Wave_read.readframes = original_frames
                tracemalloc.stop()
                event.remove(store.repo.database.engine, "before_cursor_execute", query)
                store.repo.objects.read = original
            results.append(value)
            response.raise_for_status()
            if headers and "Range" in headers and response.status_code != 206:
                raise AssertionError("Audio request did not return a byte range")
            return response

        page = measure("/api/episodes")
        measure("/api/shows")
        items = page.json()["items"]
        selected = args.episode or [item["run_id"] for item in items[:1]]
        if args.media and not selected:
            raise ValueError("Select a recorded episode with --episode to measure media")
        for identity in selected:
            base = f"/api/episodes/{identity}"
            episode = measure(base).json()
            if args.media and episode["status"] not in ("assembled", "accepted"):
                raise ValueError(f"Episode {identity} has no recording")
            measure(base + "/history")
            if episode["status"] in ("assembled", "accepted"):
                measure(base + "/script")
                measure(base + "/plan")
                measure(base + "/sources")
                if args.media:
                    for _ in range(2):
                        measure(base + f"/media?revision={episode['revision']}")
                measure(base + f"/audio?revision={episode['revision']}", {"Range": "bytes=0-65535"})
                if episode["verified_audio"]:
                    measure(base + "/findings")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
