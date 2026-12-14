"""Read provider receipts, without any external calls, and score exact reference spans."""

import sys
from unittest.mock import patch

import numpy as np

from calls import OUT, client, encode
from cases import CONTROLS, DATA, Models, corpus, facts, load, questions
from embeddings import fetch, run
from hosted import run as hosted
from limited import groups
from pool import all_texts, norm, panel
from rerank import original, rerank


def passage(j):
    _, ids, strings = corpus()
    if j >= len(ids):
        return list(CONTROLS.items())[j - len(ids)]
    return ids[j][0], strings[j]


def evaluate(name, rankings):
    rows = []
    for i, items in enumerate(rankings):

        def first(k, mark, items=items):
            return next(
                (
                    n
                    for n, (s, t) in enumerate(items, 1)
                    if s == k and norm(mark) in norm(t)
                ),
                None,
            )

        if i < 16:
            k, mark, *_ = facts[i // 2]
            rank = first(k, mark)
            alt = (
                first(
                    "S54", "Bk. 19, Ch. 5, however, is entitled Corrector sive Medicus"
                )
                if k == "S51"
                else None
            )
            rows.append({"rank": rank, "other": alt, "top": items[:6]})
        else:
            rows.append(
                {
                    "controls": [
                        next(
                            (n for n, (key, _) in enumerate(items, 1) if key == k), None
                        )
                        for k in CONTROLS
                    ],
                    "top": items[:6],
                }
            )
    assert len(rows) == 19
    (OUT / (name + ".result.json")).write_bytes(encode(rows))
    ranks = [r["rank"] or 999 for r in rows[:16]]
    print(
        name,
        [sum(v <= k for v in ranks) for k in [1, 3, 6]],
        "ranks",
        [(v if v != 999 else "-") for v in ranks],
        "alt",
        [r["other"] for r in rows[8:10]],
        "survey",
        [h[0] for h in rows[16]["top"]],
        rows[16]["controls"],
        flush=True,
    )


def full(name):
    scores, ctrl = run(name)

    def sorted_result(i):
        idx = np.argsort(-scores[i], kind="stable")[:96]
        return [passage(j) for j in idx]

    evaluate(name, [sorted_result(i) for i in range(len(questions))])
    sub(name, np.concatenate([scores, ctrl], axis=1))


def sub(name, matrix):
    shared = [j for group in groups() for j in group]
    for mode in ["shared", "panel"]:

        def ordered(i, mode=mode):
            js = shared if mode == "shared" and i < 16 else panel(i)
            return [passage(j) for j in sorted(js, key=lambda j: -matrix[i, j])]

        evaluate(name + "-" + mode, [ordered(i) for i in range(len(questions))])


def voyage():
    with client("voyage") as c:
        q = fetch(c, "voyage", questions, "query", False)
        matrix = np.full((len(q), len(all_texts())), np.nan, dtype="float32")
        for ids in groups():
            matrix[:, ids] = (
                q
                @ fetch(c, "voyage", [corpus()[2][i] for i in ids], "document", False).T
            )
        matrix[:, -2:] = (
            q @ fetch(c, "voyage", list(CONTROLS.values()), "document", False).T
        )
        sub("voyage", matrix)


def local():
    docs = corpus()[0]

    def dense(i):
        br = load(DATA / f"b{i}.json") if i < 16 else load(DATA / f"n{i - 16}.json")
        assert br["q"] == questions[i]
        return [(k, docs[k].text[a:b]) for k, a, b, _ in br["branches"]["dense"]]

    evaluate("e5", [dense(i) for i in range(19)])
    # Re-embed only the common panel, using the pinned E5 prefixes.
    with patch("os.cpu_count", return_value=2):
        m = Models()
    js = [j for g in groups() for j in g] + list(panel(16)[-2:])
    q = np.stack([m.query(t) for t in questions])
    matrix = np.full((len(q), len(all_texts())), np.nan, dtype="float32")
    matrix[:, js] = q @ m.embed([passage(j)[1] for j in js]).T
    sub("e5", matrix)
    result = []
    for i, t in enumerate(questions):
        items = [passage(j) for j in panel(i)]
        scores = m.rerank(t, [v for _, v in items])
        result.append([items[j] for j in np.argsort(-np.array(scores), kind="stable")])
    evaluate("minilm-panel", result)


def main(name):
    if name == "local":
        local()
    elif name in ("hosted", "rewrite", "semantic"):
        ids, results = hosted(False, name)
        evaluate(
            name,
            [
                [
                    (ids[h["file_id"]], " ".join(c["text"] for c in h["content"]))
                    for h in obj["data"]
                ]
                for obj in results
            ],
        )
    elif name == "voyage":
        voyage()
    elif name == "rerank":
        with client("voyage") as c:
            print(
                "without controls",
                [(passage(j)[0], score) for j, score in original(c)[:6]],
            )
            evaluate(
                "rerank-panel",
                [[passage(j) for j in rerank(c, i, "rerank-3")] for i in range(19)],
            )
    else:
        full(name)


if __name__ == "__main__":
    for name in sys.argv[1:]:
        main(name)
