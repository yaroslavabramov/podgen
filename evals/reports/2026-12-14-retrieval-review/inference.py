"""Local inference on captured, authorized SQL branch outputs. No provider calls."""

import json
import os
import resource
import sys
import time
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "backend/src"))
from podgen.retrieval.chunks import Chunk
from podgen.retrieval.config import streaming_profile
from podgen.retrieval.hybrid import HybridSearch
from podgen.retrieval.onnx_models import Models
from podgen.writing.source_tools.corpus import Source

TMP = ROOT / "tmp"
DATA = TMP / HERE.name


def load(path):
    return json.loads(path.read_bytes())


def sources():
    docs = load(TMP / "2026-12-14-followup-audit/sources.json")
    meta = load(TMP / "2026-12-14-search-retest/plan/author.json")["content"][
        "documents"
    ]
    result = {}
    for e in meta:
        if e["purpose"] == "primary":
            k = e["key"].removeprefix("source-")
            assert sha256(docs[k].encode()).hexdigest() == e["sha256"]
            result[k] = Source(e["title"], docs[k], e["sha256"])
    assert len(result) == len(docs) == 88
    return result


def reader(docs, model, branches):
    # Reuse the product ranking operation, with scope, branch order and aliases frozen.
    search = object.__new__(HybridSearch)
    search.models = model
    search.documents = docs
    search.profile = streaming_profile()
    search.index = SimpleNamespace(candidates=lambda *args, **kwargs: branches)
    search.chunks = {
        item
        for branch in branches.values()
        for _, _, aliases in branch
        for item in aliases
    }
    return search


def infer():
    with patch.object(os, "cpu_count", return_value=4):
        model = Models()
    docs = sources()
    for z in range(16):
        path = DATA / f"rank{z}.json"
        data = load(DATA / f"b{z}.json")
        if path.exists():
            assert load(path)["q"] == data["q"]
            continue
        start = time.monotonic()
        branches = {
            k: [
                (Chunk(a, b, c), 0, tuple(Chunk(*alias) for alias in aliases))
                for a, b, c, aliases in v
            ]
            for k, v in data["branches"].items()
        }
        search = reader(docs, model, branches)
        rows = search._rank(data["q"], set(docs))
        path.write_text(json.dumps({"q": data["q"], "rows": rows}))
        print(
            z,
            len(search.chunks),
            len(rows),
            round(time.monotonic() - start, 2),
            resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            flush=True,
        )


if __name__ == "__main__":
    infer()
