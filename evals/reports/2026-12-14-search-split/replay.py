"""Offline replay of the archived December 14 rankings and the planner's eight local searches."""

import json
import sys
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend/src"))
sys.path.insert(0, str(ROOT / "evals/operator/source-search"))

from benchmark import HERE, documents, measure, normalize
from podgen.retrieval.config import streaming_profile
from podgen.retrieval.preview import page
from podgen.writing.source_tools.contracts import Search
from podgen.writing.source_tools.corpus import Source
from podgen.writing.source_tools.search import search

ARCHIVE = ROOT / "tmp/2026-12-14-search-audit"
RETEST = ROOT / "tmp/2026-12-14-search-retest"
PLANNER = ROOT / "tmp/2026-12-14-planner-search"
OUT = ROOT / "tmp/2026-12-14-search-split"


def load(path):
    return json.loads(path.read_bytes())


def archive():
    for entry in load(ARCHIVE / "nov-results.json"):
        yield entry["q"], entry["rows"], entry["hits"]
    for label in ("old-paired", "old-date", "pisa-paired", "medical-paired"):
        for entry in load(ARCHIVE / f"{label}.json"):
            if label == "old-paired" and entry["result"]["n"] in (4, 64):
                continue  # Superseded by the retained date check.
            yield entry["result"]["query"], entry["rows"], entry["hits"]
    ranks = {item["query"]: item["ranked"] for item in load(RETEST / "ranks-9.json")}
    for entry in load(RETEST / "probe-9.json")["answers"][4:]:
        yield entry["query"], ranks[entry["query"]], entry["raw"]["hits"]
    for entry in load(RETEST / "ranks-1.json"):
        trace = load(next((RETEST / "plan/trace").glob("plan-5-*.request.json")))
        output = next(
            i["output"] for i in trace["input"] if "995497" in i.get("output", "")
        )
        yield entry["query"], entry["ranked"], json.loads(output)["hits"]


def render(rows, docs, question, within, offset=0):
    return page(
        rows,
        docs,
        question,
        offset,
        streaming_profile(),
        within=within,
        metadata={
            "result_version": "0" * 64,
            "result_scope": "ranked_candidates",
            "returned_candidates": len(rows),
        },
    )


def question_form(query):
    # Labels for these two fixed suites, not an automatic router for the product.
    return query.endswith("?") or query.startswith(("were ", "how did "))


def score_page(docs, check, query, result):
    engine = SimpleNamespace(
        documents=docs, search=lambda _: result, diagnostics=lambda _: {"ranked": []}
    )
    score = measure(engine, check, query)
    summary = {k: score[k] for k in ("opened", "preview", "locations")}
    summary["bytes"] = (
        len(json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode())
        if result["hits"]
        else 0
    )
    summary["long_read"] = None
    for rank, (source, _, _, start) in enumerate(score["locations"], 1):
        if source == check["source"]:
            text = normalize(docs[source].text[start : start + 9600])
            if any(normalize(marker) in text for marker in check["markers"]):
                summary["long_read"] = rank
                break
    return summary


def compare():
    saved = {}
    for query, ranked, hits in archive():
        assert query not in saved
        saved[query] = ranked, hits
    for suite in ("november", "retained"):
        for case in load(HERE / f"{suite}.json"):
            docs = documents(case, ARCHIVE / "texts")
            for check in case["checks"]:
                within = check.get("within")
                for q in check["queries"]:
                    ranked, hits = saved.pop(q)
                    original = render(ranked, docs, q, within)
                    for a, b in zip(original["hits"], hits, strict=True):
                        assert all(
                            a[k] == b[k]
                            for k in (
                                "source_id",
                                "start",
                                "end",
                                "read_start",
                                "preview",
                            )
                        ), q
                    # Preserve relative order of candidates that survived grouping.
                    dense = [h for h in ranked if "dense" in h["branch_ranks"]]
                    lexical = sorted(
                        (h for h in ranked if "lexical" in h["branch_ranks"]),
                        key=lambda h: h["branch_ranks"]["lexical"],
                    )
                    args = Search(query=q, within=within, offset=0)
                    modes = {
                        "hybrid": original,
                        "second": render(
                            ranked, docs, q, within, original["next_offset"]
                        )
                        if original["next_offset"] is not None
                        else {"hits": []},
                        "words": search(docs, {}, args),
                        "dense": render(dense, docs, q, within),
                        "lexical": render(lexical, docs, q, within),
                    }
                    scores = {
                        name: score_page(docs, check, q, result)
                        for name, result in modes.items()
                    }
                    yield {
                        "case": case["case"],
                        "target": check["markers"][0],
                        "query": q,
                        "question": question_form(q),
                        "scores": scores,
                    }
    assert not saved


def latest():
    texts = load(ROOT / "tmp/2026-12-14-followup-audit/sources.json")
    raw = load(RETEST / "plan/author.json")["content"]
    docs = {}
    for entry in raw["documents"]:
        if entry["purpose"] == "primary":
            key = entry["key"].removeprefix("source-")
            assert sha256(texts[key].encode()).hexdigest() == entry["sha256"]
            docs[key] = Source(entry["title"], texts[key], entry["sha256"])
    assert docs.keys() == texts.keys()
    cards = {}
    for n, section in enumerate(raw["sections"], 1):
        ids = dict.fromkeys(i["source_id"] for i in section["occurrences"])
        cards[f"M{n}"] = [(k, 0, len(texts[k])) for k in ids if k in docs]
    for turn in (1, 2):
        for entry in load(PLANNER / f"{turn}.results.json"):
            if entry["name"] != "search_sources":
                continue
            args = entry["arguments"]
            actual = entry["result"]["hits"]
            assert all(
                h["preview"]
                == texts[h["source_id"]][h["preview_start"] : h["preview_end"]]
                for h in actual
            )
            other = search(
                docs,
                cards,
                Search(query=args["query"], within=args["within"], offset=0),
            )
            yield {
                "query": args["query"],
                "within": args["within"],
                "hybrid": actual,
                "words": other["hits"],
            }
    for term in ["Mangaia", "Natsal"]:
        hits = search(docs, cards, Search(query=term, within=None, offset=0))
        yield {"probe": term, "next_offset": hits["next_offset"], "words": hits["hits"]}


def summary(records):
    for method in ("preview", "opened", "long_read"):
        for extra in ("second", "words", "lexical"):
            count = sum(
                bool(r["scores"]["hybrid"][method] or r["scores"][extra][method])
                for r in records
            )
            print(method, "hybrid +", extra, count)
    for label, group in (
        ("all", records),
        ("questions", [x for x in records if x["question"]]),
        ("keywords", [x for x in records if not x["question"]]),
    ):
        print(label, len(group))
        for name in ("hybrid", "dense", "lexical", "words"):
            gains, losses = [], []
            for row in group:
                a, b = (row["scores"][k]["opened"] for k in ("hybrid", name))
                if bool(a) != bool(b):
                    (gains if b else losses).append(row["query"])
            print(
                name,
                "opened",
                sum(bool(x["scores"][name]["opened"]) for x in group),
                "first",
                sum(x["scores"][name]["opened"] == 1 for x in group),
                "preview",
                sum(bool(x["scores"][name]["preview"]) for x in group),
                "gains",
                gains,
                "losses",
                losses,
            )


if __name__ == "__main__":
    records = list(compare())
    assert len(records) == 43
    summary(records)
    OUT.mkdir(exist_ok=True, parents=True)
    (OUT / "scores.json").write_text(json.dumps(records, ensure_ascii=False, indent=2))
    live = list(latest())
    assert len(live) == 10
    (OUT / "last.json").write_text(json.dumps(live, ensure_ascii=False, indent=2))
