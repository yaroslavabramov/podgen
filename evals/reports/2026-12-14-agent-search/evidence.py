"""Retrospective location checks. These offsets never enter search requests."""

from agent_traces import OUT, read, stage
from compare import corpus, rows

# Each span lies in the overlap of two actual reads, one by each role.
# Source, start, end, initial planning search, specific reviewer search.
SPANS = [
    ("S4", 51655, 51782, 0, 0),
    ("S39", 182205, 182393, 1, 2),
    ("S22", 113815, 113924, 2, 10),
    ("S54", 9481, 9541, 3, 5),
    ("S72", 1686, 1790, 4, 6),
    ("S75", 995785, 995916, 5, 4),
    ("S91", 4919, 5037, 6, 7),
    ("S47", 13981, 14060, 7, 9),
    ("S48", 19331, 19397, 7, 12),
    ("S23", 2879, 2939, 8, 1),
]


def contains(span, p):
    k, a, b = span
    return p[0] == k and p[1] <= a and p[2] >= b


def page_hits(positions, reads, turn):
    return any(
        n > turn and s == k and a < end and b > start
        for k, a, b, *_ in positions[:6]
        for n, s, start, end in reads
    )


def ranks():
    traces = read(OUT / "traces.json")
    captured = read(OUT / "search-retest-historic.json")
    orders = {
        name: read(OUT / (name + "-order.json"))
        for name in ("small", "large", "gemini")
    }
    for key, q, _ in rows():
        assert all(key in order for order in orders.values())
    docs = corpus()[0]
    for label in ("survey-plan", "survey-plan-review"):
        s = traces[label]
        print(label)
        pages = [
            r["hits"]
            for _, t, _, r in stage("survey", label[7:])
            if t == "search_sources"
        ]
        for k, a, b, j, v in SPANS:
            i = j if label == "survey-plan" else v
            key = label + "/" + str(i)
            q = s["queries"][i]
            assert any(contains((k, a, b), r[1:]) for r in s["reads"])
            (pool,) = [
                y["results"]
                for y in captured
                if y["request"]["query"] == q["query"]
                and y["request"]["within"] == q["within"]
            ]
            hit = [
                r
                for r in pool
                if contains((k, a, b), (r["source_id"], r["start"], r["end"]))
            ]
            dense = min(
                [
                    r["branch_ranks"]["dense"]
                    for r in pool
                    if "dense" in r["branch_ranks"]
                    and len(r["aliases"]) == 1
                    and contains(
                        (k, a, b),
                        (
                            r["aliases"][0]["source_id"],
                            r["aliases"][0]["start"],
                            r["aliases"][0]["end"],
                        ),
                    )
                ],
                default=None,
            )
            visible = any(
                contains(
                    (k, a, b), (r["source_id"], r["preview_start"], r["preview_end"])
                )
                for r in pages[i]
            )
            cloud = [
                next(
                    (
                        rank
                        for rank, p in enumerate(order[key], 1)
                        if contains((k, a, b), p)
                    ),
                    None,
                )
                for order in orders.values()
            ]
            print(
                i,
                k,
                dense,
                min([r["fusion_rank"] for r in hit], default=None),
                hit[0]["rank"] if hit else None,
                visible,
                *cloud,
                " ".join(docs[k].text[a:b].split())[:36],
            )
    for label, s in traces.items():
        print(
            label,
            len(s["queries"]),
            sum(bool(q["later"]) for q in s["queries"]),
            sum(bool(q["next"]) for q in s["queries"]),
            sum(bool(set(q["later"]) - set(q["before"])) for q in s["queries"]),
        )
    for name, order in [("logged", None), *orders.items()]:
        result = {}
        for key, q, _ in rows():
            label = key.split("/")[0]
            result.setdefault(label, []).append(
                page_hits(
                    q["positions"] if order is None else order[key],
                    traces[label]["reads"],
                    q["turn"],
                )
            )
        print(
            name,
            {label: (sum(values), len(values)) for label, values in result.items()},
        )


if __name__ == "__main__":
    ranks()
