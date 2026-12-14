"""Run matched Voyage requests at a bounded rate, resuming only confirmed results."""

import sys
import time

from calls import Rejected, client
from embeddings import fetch
from pool import corpus, panels
from rerank import rerank


def groups():
    n = len(corpus()[1])
    ids = sorted({k for p in panels() for k in p if k < n})
    return [ids[i : i + 28] for i in range(0, len(ids), 28)]


def compare(conn, slot, live):
    what, i = slot
    if what == "rerank":
        return rerank(conn, i, "rerank-3", live)
    return fetch(
        conn, "voyage", [corpus()[2][j] for j in groups()[i]], "document", live
    ).shape


def run():
    jobs = [("rerank", i) for i in [16, 17, 18, *range(16)]]
    if "--vectors" in sys.argv:
        jobs = [("vectors", i) for i in range(len(groups()))]
    with client("voyage", "--live" in sys.argv) as conn:
        for job in jobs:
            try:
                compare(conn, job, False)
                continue
            except FileNotFoundError:
                if "--live" not in sys.argv:
                    raise
            for tries in range(3):
                try:
                    print(time.time(), job, compare(conn, job, True), flush=True)
                    break
                except Rejected as e:
                    if e.args[0][1] != 429 or tries == 2:
                        raise
                    time.sleep(35)
            if job != jobs[-1]:
                time.sleep(22 if job[0] == "rerank" else 61)


if __name__ == "__main__":
    run()
