"""Robustness check with the first six hits from other embedding engines as distractors."""

import argparse
import time
from itertools import chain

import numpy as np

from analyze import evaluate, passage
from calls import OUT, client, load
from cases import corpus, questions
from embeddings import fetch, run
from limited import groups


def extras(models):
    ids = corpus()[1]
    keys = {
        (k, t): j for j, ((k, a, b), t) in enumerate(zip(ids, corpus()[2], strict=True))
    }
    included = set(chain.from_iterable(groups()))
    remainder = []
    for name in models:
        hits = load(OUT / (name + ".result.json"))
        new = {keys[(k, t)] for r in hits[:16] for k, t in r["top"]} - included
        included.update(new)
        ordered = sorted(new)
        # Preserve the first model's previously submitted batch boundaries.
        if name == models[0]:
            for i in range(0, len(new), 28):
                yield ordered[i : i + 28]
        else:
            remainder.extend(ordered)
    for i in range(0, len(remainder), 28):
        yield remainder[i : i + 28]


def experiment(models, live):
    chunks = list(extras(models))
    print("added", list(map(len, chunks)), flush=True)
    all_ids = list(chain.from_iterable(groups() + chunks))
    with client("voyage", live) as c:
        vectors = []
        for block in groups() + chunks:
            docs = [corpus()[2][i] for i in block]
            try:
                values = fetch(c, "voyage", docs, "document", False)
            except FileNotFoundError:
                if not live:
                    raise
                values = fetch(c, "voyage", docs, "document", True)
                print("embedded", len(docs), flush=True)
                if block != chunks[-1]:
                    time.sleep(62)
            vectors.append(values)
        q = fetch(c, "voyage", questions, "query", False)

    def score(name, matrix):
        top = [
            [passage(all_ids[j]) for j in np.argsort(-row, kind="stable")[:12]]
            for row in matrix
        ]
        evaluate(name + "-expanded", top)

    print("pool", len(all_ids))
    score("voyage", q @ np.concatenate(vectors).T)
    for m in models:
        if m != "e5":
            score(m, run(m)[0][:, all_ids])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("models", nargs="+")
    p.add_argument("--live", action="store_true")
    experiment(**vars(p.parse_args()))
