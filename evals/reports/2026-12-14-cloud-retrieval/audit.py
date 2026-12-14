"""Post-hoc sensitivity checks on archived results. Never dispatch provider calls."""

from calls import OUT, load
from cases import DATA, corpus, facts, questions
from hosted import run
from pool import norm, panel

# Same answer in a different source or excerpt. Cases belong only to this report.
ALSO = {
    "S39": [("S41", "eight multiplied by eight"), ("S36", "eight multiplied by eight")],
    "S51": [("S54", "Bk. 19, Ch. 5, however, is entitled Corrector sive Medicus")],
    "S71": [
        (
            "S71",
            "aspect (moral) they are referring to. As far as the second aspect is concerned, which is the Shariah ruling",
        )
    ],
    "S87": [("S87", "replaced with one of a caution and discharge")],
}


def first(items, labels):
    return next(
        (
            n
            for n, (source, text) in enumerate(items, 1)
            if any(k == source and norm(mark) in norm(text) for k, mark in labels)
        ),
        None,
    )


def admitted():
    _, positions, texts = corpus()
    for i, q in enumerate(questions[:16]):
        request = load(DATA / f"b{i}.json")
        assert request["q"] == q
        candidates = {
            tuple(row[:3]) for branch in request["branches"].values() for row in branch
        }
        actual = {
            (positions[n][0], texts[n]) for n in panel(i) if positions[n] in candidates
        }
        k, m, *_ = facts[i // 2]
        print(
            i,
            len(candidates),
            len(actual),
            bool(first(actual, [(k, m)])),
            bool(first(actual, [(k, m), *ALSO.get(k, [])])),
        )


def summary(ranks):
    return tuple(
        sum(rank is not None and rank <= cutoff for rank in ranks)
        for cutoff in (1, 3, 6)
    )


def main():
    admitted()
    for name in [
        "minilm-panel",
        "rerank-panel",
        "e5",
        "small",
        "large",
        "gemini",
        "hosted",
        "voyage-expanded",
    ]:
        rows = load(OUT / f"{name}.result.json")
        assert len(rows) == 19
        original = []
        more = []
        for i, row in enumerate(rows[:16]):
            k, m, *_ = facts[i // 2]
            top = row["top"]
            original.append(first(top, [(k, m)]))
            assert original[-1] == (row["rank"] if (row["rank"] or 99) <= 6 else None)
            more.append(first(top, [(k, m), *ALSO.get(k, [])]))
            if name.endswith("-panel"):
                assert all(tuple(item) in panel_texts(i) for item in top)
        print(name, summary(original), summary(more), more)
    for mode in ("hosted", "rewrite", "semantic"):
        _, answers = run(False, mode)
        print(
            mode,
            "empty RU",
            sum(not a["data"] for a in answers[1:16:2]),
            "query changed",
            sum(
                a["search_query"] != [q]
                for q, a in zip(questions, answers, strict=True)
            ),
        )


def panel_texts(i):
    _, pos, texts = corpus()
    return {(pos[n][0], texts[n]) for n in panel(i)}


if __name__ == "__main__":
    main()
