"""Verify the saved tournament against Voyage receipts. Offline only."""

from agent_traces import OUT, TMP, read
from compare import calls, corpus


def verify():
    docs = corpus()[0]
    items = read(TMP / "2026-12-14-ranking-diagnosis/0-ordered.json")
    query = read(OUT / "traces.json")["search-choice-plan"]["queries"][0]["query"]
    assert len(items) == 276
    (pool,) = [
        x["results"]
        for x in read(OUT / "search-choice-historic.json")
        if x["request"]["query"] == query
    ]
    assert {
        (a["source_id"], a["start"], a["end"]) for hit in pool for a in hit["aliases"]
    } == {(p["id"], p["start"], p["end"]) for p in items}
    for hit in pool:
        p = items[hit["fusion_rank"] - 1]
        assert {"source_id": p["id"], "start": p["start"], "end": p["end"]} in hit[
            "aliases"
        ]
    indices = list(range(len(items)))
    tokens = 0
    with calls.client("voyage") as c:
        for size in (276, 60, 12):
            assert len(indices) == size
            winners = []
            for offset in range(0, size, 30):
                block = indices[offset : offset + 30]
                passages = [
                    docs[p["id"]].text[p["start"] : p["end"]]
                    for p in (items[j] for j in block)
                ]
                request = {
                    "query": query,
                    "documents": passages,
                    "model": "rerank-3",
                    "truncation": False,
                }
                prev = calls.OUT
                try:
                    calls.OUT = OUT
                    receipt = calls.call(c, "rerank", request, "rank")
                finally:
                    calls.OUT = prev
                tokens += receipt["usage"]["total_tokens"]
                ranks = [r["index"] for r in receipt["data"]]
                assert sorted(ranks) == list(range(len(block)))
                winners.extend(block[j] for j in ranks[:6])
            indices = sorted(winners)
    print(tokens, "tokens")
    for i in winners:
        p = items[i]
        print(
            i + 1,
            p["id"],
            p["start"],
            " ".join(docs[p["id"]].text[p["start"] : p["end"]].split())[:125],
        )


if __name__ == "__main__":
    verify()
