"""Read-only whole HTTP operation probe. No provider calls, writes or generation."""

import argparse
import json
import time
import tracemalloc
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import event

from podgen.web.app import create_app
from podgen.web.config import WebConfig


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    app = create_app(WebConfig.load(args.config), start_worker=False)
    store = app.state.store
    results = []
    with TestClient(app) as client:
        client.get("/api/session").raise_for_status()

        def measure(path, headers=None):
            statements = []
            reads = []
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
                    python_peak_bytes=tracemalloc.get_traced_memory()[1],
                )
            finally:
                tracemalloc.stop()
                event.remove(store.repo.database.engine, "before_cursor_execute", query)
                store.repo.objects.read = original
            results.append(value)
            return response

        page = measure("/api/episodes")
        measure("/api/shows")
        items = page.json()["items"]
        if items:
            episode = items[0]
            base = f"/api/episodes/{episode['run_id']}"
            measure(base)
            measure(base + "/history")
            if episode["status"] in ("assembled", "accepted"):
                measure(base + "/editorial")
                measure(base + f"/audio?revision={episode['revision']}", {"Range": "bytes=0-65535"})
                if episode["verified_audio"]:
                    measure(base + "/findings")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
