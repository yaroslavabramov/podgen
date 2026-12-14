"""Trace the four archived plan drafts from each research order to the next model inputs."""

import json
from collections import Counter
from hashlib import sha256
from pathlib import Path

ARCHIVE = Path(__file__).resolve().parents[3] / "tmp"
RUNS = (
    "focus/exa-medium",
    "gemini-focus/plan",
    "valyu-focus/plan",
    "search-retest/plan",
)


def load(path):
    return json.loads(path.read_bytes())


def exchanges(directory):
    # Tool results recur in later model inputs. Count each call only once.
    trace = directory / "trace"
    calls, outputs = {}, {}
    for path in trace.glob("plan-[0-9]*.response.json"):
        for call in load(path)["output"]:
            if call.get("name") in {"request_research", "read_research_result", "select_research_result"}:
                calls[call["call_id"]] = (call["name"], json.loads(call["arguments"]))
    for path in trace.glob("plan-[0-9]*.request.json"):
        for item in load(path)["input"]:
            if item.get("type") == "function_call_output" and item["call_id"] in calls:
                value = json.loads(item["output"])
                assert outputs.setdefault(item["call_id"], value) == value
    assert calls.keys() == outputs.keys()
    for key, (name, args) in calls.items():
        yield name, args, outputs[key]


def check_run(directory):
    orders, reads, selected = {}, {}, set()
    for name, args, output in exchanges(directory):
        if name == "request_research":
            question = args["question"]
            assert question == output["title"] and question not in orders
            orders[question] = args["reason"], output
        elif name == "read_research_result":
            passage = output["material_passage"]
            assert passage["material_id"] == args["result_id"]
            reads.setdefault(args["result_id"], []).append((passage["start"], passage["text"]))
        elif output.get("selected"):
            assert args["result_id"] == output["result_id"]
            selected.add(args["result_id"])

    counts, seen = Counter(), set()
    for folder in sorted(directory.glob("research-*")):
        handoff = load(folder / "handoff.json")
        question = handoff["question"]
        reason, receipt = orders.pop(question)
        assert reason == handoff["reason"]
        rid = receipt["report_id"]
        assert rid not in seen
        seen.add(rid)
        raw, result = load(folder / "exa/result.json"), load(folder / "result.json")
        assert raw["id"] == result["provider_job_id"]
        assert raw["status"] == result["status"] == "completed"
        assert receipt["status"] == "resolved"
        line = result["line_research"]
        accepted, rejected = line["findings"], line["rejected"]
        assert all(row["reason"] == "quote_not_in_read_text" for row in rejected)
        proposed = raw["output"]["structured"]["findings"]
        assert Counter((r["url"], r["quote"]) for r in proposed) == Counter(
            (r["url"], r["quote"]) for r in accepted + rejected
        )
        assert {r["url"] for r in accepted} == {r["reported_url"] for r in receipt["reported_source_map"]}
        report = (folder / "report.md").read_bytes()
        assert sha256(report).hexdigest() == result["report_text_blob"]["sha256"]
        text = report.decode()
        assert (0, text) in reads[rid]
        assert text.splitlines()[0] == "# " + question
        assert all(row["quote"] in text for row in accepted)
        category = "quoted" if accepted else "leads_only" if line["leads"] else "title_only"
        assert bool(text.partition("\n")[2].strip()) == (category != "title_only")
        counts.update([category])
        counts.update(accepted=len(accepted), proposed=len(proposed))
        if not accepted:
            print(directory, rid, category, "selected in first draft" if rid in selected else "")
    assert not orders and selected <= seen and seen == reads.keys()
    return counts


if __name__ == "__main__":
    total = Counter()
    for run in RUNS:
        counts = check_run(ARCHIVE / ("2026-12-14-" + run))
        print(run, dict(counts))
        total.update(counts)
    assert total == Counter(quoted=10, leads_only=4, title_only=2, accepted=15, proposed=29)
    print("Historical failures reproduced: 6 of 16 resolved orders had no matched quotation.")
