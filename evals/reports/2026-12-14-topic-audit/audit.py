"""Replay the local evidence for the topic-selection review. No model or database calls."""

import json
from collections import Counter
from hashlib import sha256
from pathlib import Path

from podgen.domain.canonical import digest

HERE = Path(__file__).resolve().parent
TMP = HERE.parents[2] / "tmp"
ARCHIVE = TMP / HERE.name
RUNS = {
    "base30": "13-length-pair/30",
    "base60": "13-length-pair/60",
    "openG": "13-open-selection/60",
    "openE": "13-geography/exa-medium",
    "openV": "13-geography/valyu-standard",
    "cheapE": "13-explore/exa-medium",
    "E": "14-focus/exa-medium",
    "G": "14-gemini-focus/plan",
    "V": "14-valyu-focus/plan",
    "R": "14-search-retest/plan",
}


def load(path):
    return json.loads(path.read_bytes())


def calls(case, role="plan"):
    return load(ARCHIVE / f"{case}-{role}.json")


def run(case):
    return TMP / ("2026-12-" + RUNS[case])


def materials(case):
    path = run(case) / "author.json"
    if case in ("base30", "base60", "openG"):
        path = run("base30").parent / "author.json"
    return load(path)["content"]


def documents(case):
    data = load(ARCHIVE / f"{case}-text.json")
    for row in materials(case)["documents"]:
        body = data[row["key"].removeprefix("source-")]
        assert sha256(body.encode()).hexdigest() == row["sha256"]
    return data


def payload(request):
    return {
        key: value
        for c in request["input"][0]["content"]
        for key, value in json.loads(c["text"]).items()
    }


def inspect_run(case):
    folder = run(case)
    final = folder if (folder / "accepted.json").exists() else folder / "continuation"
    initial = load(folder / "plan.json")
    review = load(folder / "plan-review.json")
    accepted = load(final / "accepted.json")
    receipt = load(final / "accepted-review.json")
    assert receipt["candidate_plan_hash"] == digest(accepted)
    assert receipt["output"]["decision"] == "accept"
    request = load(
        folder / ("plan-first.json" if case == "base60" else "first-request.json")
    )
    assignment = payload(request)
    assert assignment["assignment"]["format"] == "solo"
    assert len(assignment["assignment"]["speakers"]) == 1
    candidate = payload(load(folder / "plan-review-request.json"))
    assert assignment["research_contents"] == candidate["research_contents"]
    draft = candidate["candidate_plan"]["plan"]
    refs = set()
    for a in [draft["opening"], *draft["acts"]]:
        refs.update(a["material_refs"])
        a["material_refs"] = ["section-" + i[1:].zfill(3) for i in a["material_refs"]]
    assert draft == initial["plan"]
    for a, b in zip(draft["acts"], accepted["plan"]["acts"], strict=True):
        assert a["act_id"] == b["act_id"]
        assert set(a["material_refs"]) == set(b["material_refs"])
    planner = calls(case)
    reader = calls(case, "plan-review")
    read = {
        r["material_passage"]["material_id"]
        for _, n, _, r in reader
        if n == "read_material"
    }
    assert read == refs
    searches = [a for _, n, a, _ in planner if n == "search_sources"]
    orders = [(turn, a) for turn, n, a, _ in planner if n == "request_research"]
    reads = [i for i, n, a, r in planner if n == "read_source" and "passage" in r]
    if case in ("G", "E", "V", "R"):
        report = documents(case)["report"]
        for turn, name, _, result in planner:
            if name == "read_material":
                p = result["material_passage"]
                assert turn < orders[0][0]
                assert p["text"] == report[p["report_start"] : p["report_end"]]
        assert min(reads) >= orders[0][0]
        assert all(i >= orders[0][0] for i, n, _, _ in planner if n == "search_sources")
    print(
        case,
        review["decision"],
        " | ".join(a["title"] for a in accepted["plan"]["acts"]),
    )
    print("  all sources", [a["query"] for a in searches if not a["within"]])
    return Counter(
        acts=len(draft["acts"]),
        sections=len(read),
        searches=len(searches),
        nonempty=sum(bool(a["query"]) for a in searches),
        global_searches=sum(a["within"] is None for a in searches),
        reviewer_searches=sum(n == "search_sources" for _, n, _, _ in reader),
        requests=len(orders),
        revisions=int(review["decision"] == "revise"),
        findings=len(review["findings"]),
    )


def ranges(case, source, body):
    for role in ("plan", "plan-review"):
        for _, name, args, result in calls(case, role):
            if (
                name == "read_source"
                and args["source_id"] == source
                and "passage" in result
            ):
                p = result["passage"]
                assert body[p["start"] : p["end"]] == p["text"]
                yield role, name, p["start"], p["end"]
            if name == "search_sources":
                for p in result.get("hits", []):
                    if p["source_id"] == source:
                        yield role, name, p["start"], p["end"]


def audit_passages():
    book = documents("base60")["S51"]
    for case in ("orig30", "orig45", "base30", "base60", "openG"):
        spans = list(ranges(case, "S51", book))
        assert any(
            role == "plan" and name == "read_source" and a <= 884443 < b
            for role, name, a, b in spans
        )
        for lo, hi in [(160509, 161290), (340551, 341455), (567855, 569640)]:
            assert not any(a < hi and lo < b for _, _, a, b in spans)
    old = documents("openV")
    for i in range(87, 93):
        sid = f"S{i}"
        assert not list(ranges("openV", sid, old[sid]))
    for case in ("G", "R"):
        docs = documents(case)
        assert not list(ranges(case, "S7", docs["S7"]))
        assert not list(ranges(case, "S8", docs["S8"]))
        assert list(ranges(case, "S87", docs["S87"])) == [
            ("plan", "read_source", 0, 9600)
        ]
    fifth = next(
        r["hits"][4]
        for turn, name, args, r in calls("R")
        if turn == 2
        and name == "search_sources"
        and args["query"] == "Jin Ping Mei fellatio flute servant high graphic"
    )
    assert fifth["source_id"] == "S48" and fifth["end"] < 19331
    assert ("plan", "read_source", 13500, 20000) in ranges(
        "R", "S48", documents("R")["S48"]
    )
    assert "игра на флейте" in (run("R") / "accepted.md").read_text().lower()
    japan = "https://cedar.wwu.edu/library_researchaward/10"
    old_exa, new_exa = documents("cheapE"), documents("E")
    assert japan in old_exa["report"] and japan in new_exa["report"]
    assert "S9" not in old_exa
    assert any(
        role == "plan" and name == "read_source" and a <= 16013 < b
        for role, name, a, b in ranges("E", "S10", new_exa["S10"])
    )


if __name__ == "__main__":
    totals = sum((inspect_run(k) for k in RUNS), Counter())
    print(totals)
    audit_passages()
