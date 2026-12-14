"""Replay exact queries. Corpus embeddings are read-only. No model-generated answers."""

import sys

import numpy as np

from agent_traces import NEW, OUT, TMP, read

sys.path.insert(0, str(OUT.parents[1] / "evals/reports/2026-12-14-cloud-retrieval"))
import calls
from cases import DATA, corpus, questions
from embeddings import SPECS, fetch


def rows():
    docs, _ids, _texts = corpus()
    ranges = read(DATA / "ranges.json")
    original = {tuple(r[:3]) for r in ranges}
    scope = {
        "M" + str(i): {o["source_id"] for o in s["occurrences"]} & docs.keys()
        for i, s in enumerate(read(NEW / "author.json")["content"]["sections"], 1)
    }
    for label, trace in read(OUT / "traces.json").items():
        name = label.split("-plan")[0]
        archive = TMP / "2026-12-14-search-audit" if name in ["old", "pisa"] else OUT
        history = read(
            archive
            / (("search-retest" if name == "survey" else name) + "-historic.json")
        )
        for j, q in enumerate(trace["queries"]):
            offset = q["offset"]
            (pool,) = [
                y["results"]
                for y in history
                if y["request"]["query"] == q["query"]
                and y["request"]["within"] == q["within"]
                and q["positions"]
                == [
                    [r[k] for k in ("source_id", "start", "end", "read_start")]
                    for r in y["results"][offset : offset + q["count"]]
                ]
            ]
            assert len(pool) == q["returned"]
            if name in ["old", "pisa"] or q["within"] in ["S96", "S98"]:
                continue
            w = q["within"]
            allowed = scope.get(w, {w}) if w else set(docs)
            assert all(
                a["source_id"] in allowed
                and (a["source_id"], a["start"], a["end"]) in original
                for r in pool
                for a in r["aliases"]
            )
            yield label + "/" + str(j), q, allowed


def run():
    _docs, _ids, texts = corpus()
    jobs = list(rows())
    todo = list(
        dict.fromkeys(q["query"] for _, q, _ in jobs if q["query"] not in questions)
    )
    print(len(jobs), len(todo))
    assert len(jobs) == 38 and len(todo) == 37
    indices = {}
    for i, (*_, digest) in enumerate(read(DATA / "ranges.json")):
        indices.setdefault(digest, len(indices))
    assert len(indices) == len(texts)
    for name in ["small", "large", "gemini"]:
        provider, _, batch = SPECS[name]
        with calls.client(provider) as c:
            cached = fetch(c, name, questions, "query", False)
            prev = calls.OUT
            try:
                calls.OUT = OUT
                fresh = fetch(c, name, todo, "query", False)
            finally:
                calls.OUT = prev
            vectors = dict(zip(questions, cached, strict=True)) | dict(
                zip(todo, fresh, strict=True)
            )
            queries = np.stack([vectors[q["query"]] for _, q, _ in jobs])
            scores = np.concatenate(
                [
                    queries @ fetch(c, name, texts[j : j + batch], "document", False).T
                    for j in range(0, len(texts), batch)
                ],
                axis=1,
            )
        rankings = {}
        ranges = read(DATA / "ranges.json")
        for (k, q, allowed), row in zip(jobs, scores, strict=True):
            windows = {}
            for s, a, b, d in ranges:
                if s in allowed:
                    windows.setdefault(indices[d], (s, a, b))
            rankings[k] = [windows[i] for i in sorted(windows, key=lambda i: -row[i])]
        (OUT / (name + "-order.json")).write_bytes(calls.encode(rankings))
        print(name, len(rankings), flush=True)


if __name__ == "__main__":
    run()
