"""Measure display changes on fixed, previously ranked search results. No model calls."""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [
    str(HERE.parent / f"2026-12-14-{suite}")
    for suite in ("retrieval-review", "search-split")
]

from inference import DATA, load, sources
from podgen.retrieval.config import DIVERSE_STREAMING_PROFILE, streaming_profile
from podgen.retrieval.preview import page
from replay import ARCHIVE, archive, documents, score_page
from replay import HERE as CASES


def questions():
    docs = sources()
    cases = load(HERE.parent / "2026-12-14-retrieval-review/questions.json")
    for i, (source, mark, english, russian) in enumerate(cases):
        for j, query in enumerate((english, russian)):
            ranked = load(DATA / f"rank{2 * i + j}.json")
            assert ranked["q"] == query
            yield docs, {"source": source, "markers": [mark]}, query, ranked["rows"]


def historical():
    saved = {q: rows for q, rows, _ in archive()}
    for suite in ("november", "retained"):
        for case in load(CASES / f"{suite}.json"):
            docs = documents(case, ARCHIVE / "texts")
            for check in case["checks"]:
                for query in check["queries"]:
                    yield docs, check, query, saved.pop(query)
    assert not saved


def compare(cases):
    scores = []
    for docs, check, query, rows in cases:
        pair = []
        for profile in DIVERSE_STREAMING_PROFILE, streaming_profile():
            response = page(
                rows,
                docs,
                query,
                0,
                profile,
                within=check.get("within"),
                metadata={
                    "result_version": "0" * 64,
                    "result_scope": "ranked_candidates",
                    "returned_candidates": len(rows),
                },
            )
            score = score_page(docs, check, query, response)
            assert score["bytes"] <= profile["max_response_bytes"]
            pair.append(score)
        scores.append(pair)
    print(len(scores), "queries")
    for name in ("preview", "opened", "long_read"):
        print(
            name,
            [sum(bool(p[i][name]) for p in scores) for i in range(2)],
            "lost",
            sum(bool(a[name]) and not b[name] for a, b in scores),
        )
    print("bytes", [sum(p[i]["bytes"] for p in scores) for i in range(2)])


if __name__ == "__main__":
    compare(questions())
    compare(historical())
