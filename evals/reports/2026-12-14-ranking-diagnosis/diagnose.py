"""Replay saved candidate rankings. No database or external model requests."""

import sys
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "2026-12-14-search-split"))
import replay
from podgen.retrieval import onnx_models

TMP = replay.ROOT / "tmp"
DATA = TMP / HERE.name


def policies(rows):
    yield "hybrid", rows
    for limit in (16, 32, 48, 64, 96, 128):
        yield str(limit), [h for h in rows if h["fusion_rank"] <= limit]
    yield "score >= 0.03", [h for h in rows if h["scores"]["reranker"] >= 0.03]
    yield "fusion", sorted(rows, key=lambda h: h["fusion_rank"])
    yield "no lexical-only", [h for h in rows if set(h["branch_ranks"]) != {"lexical"}]


def compare():
    saved = {q: rows for q, rows, _ in replay.archive()}
    results = []
    for suite in ("november", "retained"):
        for case in replay.load(replay.HERE / f"{suite}.json"):
            docs = replay.documents(case, replay.ARCHIVE / "texts")
            for check in case["checks"]:
                for q in check["queries"]:
                    scores = {}
                    for key, rows in policies(saved.pop(q)):
                        page = replay.render(rows, docs, q, check.get("within"))
                        scores[key] = (
                            replay.score_page(docs, check, q, page)["opened"]
                            is not None
                        )
                    results.append(scores)
    assert not saved and len(results) == 43
    print("policy, recovered, losses, wins, S69 on failed query")
    for key, rows in policies(replay.load(DATA / "0-rank.json")):
        print(
            key,
            sum(r[key] for r in results),
            sum(r["hybrid"] and not r[key] for r in results),
            sum(not r["hybrid"] and r[key] for r in results),
            sum(h["source_id"] == "S69" for h in rows[:6]),
        )


def controls():
    q = replay.load(TMP / "2026-12-14-search-choice/1.results.json")[0]["arguments"][
        "question"
    ]
    docs = replay.load(TMP / "2026-12-14-followup-audit/sources.json")
    ordered = replay.load(DATA / "0-ordered.json")
    texts = [docs[h["id"]][h["start"] : h["end"]] for h in ordered]
    rows = replay.load(DATA / "0-rank.json")
    assert rows[0]["fusion_rank"] == 239 and onnx_models.BATCH == 8
    assert len(ordered) == 276 and len(rows) == 273
    with patch.object(onnx_models.os, "cpu_count", return_value=2):
        model = onnx_models.Models()
    batch = texts[232:240]
    original = batch[6]
    repaired = """LES.

I. Quaestiones de Castitate et Luxuria, 3a ed. 132 p.

II. Quaest. de Embryologia et de Ministratione Baptisma­tis, editio altera, 88 p.

III. Quaest. de Variis Poenitentium Categoriis, editio altera. 187 p.

IV. Quaest. de Poenitentiae Ministro Eiusque Officiis, unum vo"""
    assert "".join(original.split()) == "".join(repaired.split())
    for text in [original, repaired]:
        batch[6] = text
        print(
            "original" if text == original else "spaces removed",
            model.rerank(q, batch)[6],
            model.rerank(q, [text])[0],
        )
    scores = model.rerank(q, texts[:96])
    for k in [32, 96]:
        # Both cuts end at full batch boundaries.
        top = sorted(range(k), key=lambda i: -scores[i])[:6]
        print(k, [(i + 1, ordered[i]["id"]) for i in top])


if __name__ == "__main__":
    compare()
    controls()
