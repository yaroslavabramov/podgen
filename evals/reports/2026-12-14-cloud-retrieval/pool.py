"""Freeze matched hard negatives before inspecting any cloud rankings."""

from functools import lru_cache

from cases import CONTROLS, DATA, corpus, facts, load


def norm(t):
    return " ".join(t.casefold().split())


@lru_cache(maxsize=1)
def panels():
    _, ids, texts = corpus()
    idx = {item: n for n, item in enumerate(ids)}

    def top(rows):
        return [
            idx[h["source_id"], h["start"], h["end"]]
            for h in rows
            if (h["source_id"], h["start"], h["end"]) in idx
        ]

    out = []
    for f, (k, needle, *_) in enumerate(facts):
        target = next(
            i
            for i, (key, *_) in enumerate(ids)
            if key == k and norm(needle) in norm(texts[i])
        )
        duo = [top(load(DATA / f"rank{i}.json")["rows"]) for i in [2 * f, 2 * f + 1]]
        merged = list(dict.fromkeys([target] + [n for pair in zip(*duo) for n in pair]))
        out.append(sorted(merged[:10]))
    broken = load(DATA.parent / "2026-12-14-ranking-diagnosis/0-rank.json")

    def dense(i):
        return [
            idx[tuple(v[:3])] for v in load(DATA / f"n{i}.json")["branches"]["dense"]
        ]

    other = list(
        dict.fromkeys(top(broken)[:6] + dense(0)[:4] + dense(1)[:4] + dense(2)[:4])
    )
    out.append(sorted(other) + [len(ids), len(ids) + 1])
    return out


def panel(i):
    return panels()[min(i // 2, 8)]


def all_texts():
    return corpus()[2] + list(CONTROLS.values())
