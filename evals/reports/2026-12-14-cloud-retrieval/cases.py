"""Read one captured corpus and fixed pre-existing probes."""

import sys
from functools import lru_cache

from calls import HERE, load

sys.path.insert(0, str(HERE.parent / "2026-12-14-retrieval-review"))
from control import CONTROLS
from inference import DATA, Models, sources

facts = load(HERE.parent / "2026-12-14-retrieval-review" / "questions.json")
questions = [q for _, _, *pair in facts for q in pair] + [
    load(DATA / f"n{i}.json")["q"] for i in range(3)
]


@lru_cache(maxsize=1)
def corpus():
    docs = sources()
    windows = {}
    for k, a, b, digest in load(DATA / "ranges.json"):
        windows.setdefault(digest, (k, a, b))
    ids = list(windows.values())
    return docs, ids, [docs[k].text[a:b] for k, a, b in ids]


__all__ = ["CONTROLS", "DATA", "Models", "corpus", "facts", "load", "questions"]
