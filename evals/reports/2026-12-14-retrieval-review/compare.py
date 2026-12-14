"""Compare retrieval stages on the same passages, before and after ranking."""

import json
import re
import sqlite3
import sys
from collections import Counter
from contextlib import closing

from inference import DATA, HERE, load, sources

sys.path.insert(0, str(HERE.parent / "2026-12-14-search-split"))
import replay
from benchmark import normalize


def bm25(db, docs):
    db.execute("create virtual table windows using fts5(body, tokenize='unicode61')")
    windows = {}
    for k, a, b, digest in load(DATA / "ranges.json"):
        windows.setdefault(digest, (k, a, b))
    rows = list(windows.values())
    db.executemany(
        "insert into windows(body) values(?)",
        ((docs[k].text[a:b],) for k, a, b in rows),
    )

    def search(q):
        phrase = " OR ".join('"' + v + '"' for v in re.findall(r"\w+", q))
        return [
            rows[i - 1]
            for (i,) in db.execute(
                "select rowid from windows where windows match ? order by rank,rowid limit 96",
                (phrase,),
            )
        ]

    return search


def combine(*lists):
    scores = Counter()
    for items in lists:
        for i, row in enumerate(items, 1):
            scores[row] += 1 / (60 + i)
    return sorted(scores, key=lambda h: (-scores[h], h))


def locations(rows):
    return [(h["source_id"], h["start"], h["end"]) for h in rows]


def score(docs, check, q, rows):
    result = replay.render(rows, docs, q, check.get("within"))
    report = replay.score_page(docs, check, q, result)
    return [report["preview"], report["opened"], report["long_read"]]


def rank(docs, check, items):
    for pos, (k, a, b) in enumerate(items, 1):
        if k != check["source"]:
            continue
        text = normalize(docs[k].text[a:b])
        if any(normalize(mark) in text for mark in check["markers"]):
            return pos
    return None


def display(docs, check, q, rows):
    result = replay.render(rows, docs, q, check.get("within"))
    hits = result["hits"]

    def size():
        return len(
            json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode()
        )

    initial = size()
    for hit in hits[:3]:
        hit["preview"] = docs[hit["source_id"]].text[hit["start"] : hit["end"]]
        hit["preview_start"] = hit["start"]
        hit["preview_end"] = hit["end"]
    return replay.score_page(docs, check, q, result)["preview"], initial, size()


def full(db):
    docs = sources()
    search = bm25(db, docs)
    questions = load(HERE / "questions.json")
    for i in range(17):
        b = load(DATA / f"b{i}.json")
        q = b["q"]
        branches = {k: [tuple(row[:3]) for row in v] for k, v in b["branches"].items()}
        merged = combine(*branches.values())
        lexical = search(q)
        modes = {
            **branches,
            "BM25": lexical,
            "dense+BM25": combine(branches["dense"], lexical),
            "merged": merged,
        }
        if i == 16:
            for name, v in modes.items():
                print(
                    name,
                    "S69",
                    sum(k == "S69" for k, *_ in v),
                    "top",
                    [k for k, *_ in v[:6]],
                )
            break
        k, mark, en, ru = questions[i // 2]
        assert q == (ru if i % 2 else en)
        check = {"source": k, "markers": [mark]}
        path = DATA / f"rank{i}.json"
        assert path.exists()
        saved = load(path)
        assert saved["q"] == q
        rows = saved["rows"]
        for h in rows:
            assert merged[h["fusion_rank"] - 1] in locations(h["aliases"])
        modes["ranked"] = locations(rows)
        result = {name: rank(docs, check, v) for name, v in modes.items()}
        preview, opened, long = score(docs, check, q, rows)
        if not opened:
            alternative = {
                "source": "S54",
                "markers": [
                    "Bk. 19, Ch. 5, however, is entitled Corrector sive Medicus"
                ],
            }
            print(
                "Other source for Burchard",
                score(docs, alternative, q, rows) if k == "S51" else None,
            )
        print(
            i,
            k,
            *[v or "-" for v in result.values()],
            "=>",
            preview,
            opened,
            long,
            rows[0]["source_id"],
        )
        yield dict(
            **result,
            display=display(docs, check, q, rows),
            preview=preview,
            opened=opened,
            long=long,
            source=next(
                (j for j, row in enumerate(rows, 1) if row["source_id"] == k), None
            ),
        )


def previous():
    saved = {q: rows for q, rows, _ in replay.archive()}
    for suite in ("november", "retained"):
        for case in replay.load(replay.HERE / f"{suite}.json"):
            docs = replay.documents(case, replay.ARCHIVE / "texts")
            for check in case["checks"]:
                for q in check["queries"]:
                    rows = saved.pop(q)
                    prev, opened, long = score(docs, check, q, rows)
                    result = {}
                    for name in ("dense", "lexical", "exact"):
                        items = sorted(
                            (r for r in rows if name in r["branch_ranks"]),
                            key=lambda r: r["branch_ranks"][name],
                        )
                        result[name] = rank(docs, check, locations(items))
                    result["merged"] = rank(
                        docs,
                        check,
                        locations(sorted(rows, key=lambda r: r["fusion_rank"])),
                    )
                    result["ranked"] = rank(docs, check, locations(rows))
                    if not opened:
                        print(q[:52], result["merged"], result["ranked"])
                    yield dict(
                        **result,
                        display=display(docs, check, q, rows),
                        preview=prev,
                        opened=opened,
                        long=long,
                    )
    assert not saved


def summary(rows):
    if rows:
        print("n", len(rows), "top1 / 6 / 50 / any")
        values = [r["display"] for r in rows]
        print(
            "top3 expanded, original bytes, new bytes, over budget",
            sum(bool(v[0]) for v in values),
            sum(v[1] for v in values),
            sum(v[2] for v in values),
            sum(v[2] > 6144 for v in values),
        )
        for key in rows[0]:
            if key == "display":
                continue
            print(
                key,
                *[
                    sum(bool(r[key] and r[key] <= k) for r in rows)
                    for k in (1, 6, 50, 999)
                ],
            )


if __name__ == "__main__":
    with closing(sqlite3.connect(":memory:")) as db:
        rows = list(full(db))
    old = list(previous())
    assert len(rows) == 16 and len(old) == 43
    for group in (rows, rows[::2], rows[1::2], old):
        summary(group)
