"""First draft and first review, including only actual tool exchanges."""

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
TMP = HERE.parents[2] / "tmp"
OUT = TMP / HERE.name
NEW = TMP / "2026-12-14-search-retest" / "plan"
PROBES = ("planner-search", "search-choice")


def read(path):
    return json.loads(path.read_bytes())


def turns(items):
    replies = {
        i["call_id"]: json.loads(i["output"])
        for i in items
        if i.get("type") == "function_call_output"
    }
    n = 0
    closed = True
    for i in items:
        if i.get("type") == "function_call_output":
            closed = True
        if i.get("type") != "function_call":
            continue
        if closed:
            n += 1
        closed = False
        yield n, i["name"], json.loads(i["arguments"]), replies[i["call_id"]]


def stage(case, role):
    if case in ("old", "pisa"):
        archived = read(OUT / f"{case}-{role}.json")
        assert any(t.get("name") == "search_sources" for t in archived["tools"])
        yield from turns(archived["turns"][-1])
    elif case == "survey":
        requests = [
            read(p) for p in (NEW / "trace").glob(role + "-[0-9]*.request.json")
        ]
        request = max(requests, key=lambda r: len(r["input"]))
        assert any(
            t.get("name") == "search_sources" for r in requests for t in r["tools"]
        )
        # A context refresh can discard a previous batch. Fail on unseen searches or reads.
        visible = {
            i["call_id"] for i in request["input"] if i.get("type") == "function_call"
        }
        assert all(
            i["call_id"] in visible
            for r in requests
            for i in r["input"]
            if i.get("name") in ("search_sources", "read_source")
        )
        yield from turns(request["input"])
    else:
        path = TMP / ("2026-12-14-" + case)
        for n in (1, 2):
            response = read(path / f"{n}.response.json")
            actions = [
                i for i in response["output"] if i.get("type") == "function_call"
            ]
            for i, r in zip(actions, read(path / f"{n}.results.json"), strict=True):
                assert (
                    i["name"] == r["name"]
                    and json.loads(i["arguments"]) == r["arguments"]
                )
                yield n, r["name"], r["arguments"], r["result"]


def cases():
    for case in ("old", "pisa", "survey", *PROBES):
        for role in ["plan"] if case in PROBES else ["plan", "plan-review"]:
            events = list(stage(case, role))
            reads = []
            for turn, name, _, result in events:
                if name == "read_source" and "passage" in result:
                    p = result["passage"]
                    reads.append((turn, p["source_id"], p["start"], p["end"]))
            records = []
            for turn, name, args, result in events:
                if name not in ("search_sources", "search_by_meaning"):
                    continue
                hits = result["hits"]

                def matches(readings, hits=hits):
                    return [
                        k
                        for k, h in enumerate(hits, 1)
                        if any(
                            src == h["source_id"] and lo < h["end"] and hi > h["start"]
                            for _, src, lo, hi in readings
                        )
                    ]

                later = [r for r in reads if r[0] > turn]
                earlier = [r for r in reads if r[0] <= turn]
                records.append(
                    {
                        "turn": turn,
                        "offset": args.get("offset", 0),
                        "query": args.get("query", args.get("question")),
                        "within": args["within"],
                        "count": len(hits),
                        "before": matches(earlier),
                        "later": matches(later),
                        "next": matches([r for r in later if r[0] == turn + 1]),
                        "positions": [
                            [h[k] for k in ("source_id", "start", "end", "read_start")]
                            for h in hits
                        ],
                        "version": result.get("result_version"),
                        "returned": result["total_hits"],
                    }
                )
            yield case, role, records, reads


if __name__ == "__main__":
    summary = {}
    for case, role, records, reads in cases():
        label = case + "-" + role
        summary[label] = {"queries": records, "reads": reads}
        print(label, len(records), sum(bool(r["later"]) for r in records), len(reads))
        for i, r in enumerate(records):
            print(
                i, r["turn"], r["within"], r["returned"], r["later"], r["query"][:130]
            )
    (OUT / "traces.json").write_text(json.dumps(summary, ensure_ascii=False))
