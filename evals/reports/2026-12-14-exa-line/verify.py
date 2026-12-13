"""Recheck this archived comparison offline, including quote spans and charges."""

import json
from collections import Counter
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from podgen.research.line.engine import verify
from podgen.research.line.report import render

ROOT = Path(__file__).resolve().parents[3] / "tmp"
TRIAL = ROOT / "2026-12-14-exa-line"
CONTROL = ROOT / "2026-12-13-explore/exa-medium"
QUESTIONS = ("peru", "manuals", "film", "greece", "testimony")


def load(path):
    return json.loads(path.read_bytes())


def verify_run(directory, documents, ids):
    result = load(directory / "result.json")
    assert result["status"] == "completed"
    assert result["id"] == load(directory / "create.raw")["id"]
    assert result["id"] not in ids
    ids.add(result["id"])
    req = load(directory / "request.json")
    assert result["request"]["query"] == req["query"]
    assert result["request"]["effort"] == directory.parent.name == req["effort"]
    assert (
        req["query"] == load(TRIAL / "low" / directory.name / "request.json")["query"]
    )
    payload = json.loads(req["query"].split("User payload:\n")[1])
    handoffs = [load(f) for f in CONTROL.glob("research-*/handoff.json")]
    assert (
        sum(
            (payload["user_request"], payload["reason"]) == (h["question"], h["reason"])
            for h in handoffs
        )
        == 1
    )
    parsed = result["output"]["structured"]
    urls = {item["url"] for item in parsed["findings"]}
    contents = load(directory / "contents.raw")
    assert set(load(directory / "contents.intent")["urls"]) == urls - documents.keys()
    for row in contents["results"]:
        assert row["url"] not in documents and row["text"]
        documents[row["url"]] = row["text"]
    extract = load(directory / "extract.json")
    assert set(extract["reads"]) == urls
    pages = {sid: documents[url] for url, sid in extract["reads"].items()}
    accepted, rejected, leads = verify(
        parsed, extract["reads"], SimpleNamespace(text=pages.__getitem__), []
    )
    assert (accepted, rejected, leads) == (
        extract["accepted"],
        extract["rejected"],
        extract["leads"],
    )
    assert (
        render(SimpleNamespace(assignment=payload), accepted, leads)
        == (directory / "extract.md").read_text()
    )
    native = load(directory / "checked.json")
    reads = {
        url: row["source_id"]
        for url, row in native["docs"].items()
        if row.get("source_id")
    }
    originals = directory.parent / "sources"

    def text(sid):
        return (originals / f"{sid}.txt").read_bytes().decode()

    direct = verify(parsed, reads, SimpleNamespace(text=text), [])
    assert direct == (native["accepted"], native["rejected"], native["leads"])
    receipts = [load(f) for f in directory.glob("*.meta")]
    assert all(r.get("code", r.get("status")) == 200 for r in receipts)
    elapsed = (
        max(r["end"] for r in receipts if "end" in r)
        - load(directory / "intent.json")["start"]
    )
    return Counter(
        found=len(parsed["findings"]),
        admitted=len(accepted),
        direct=len(direct[0]),
        elapsed=elapsed + extract["fetch"] + extract["verify"],
        searches=result["usage"]["searches"],
        agent=Decimal(str(result["costDollars"]["total"])),
        pages=Decimal(str(contents["costDollars"]["total"])),
        calls=len(receipts),
        received=sum(r["received"] for r in receipts),
        sent=sum(r["sent"] for r in receipts),
    )


if __name__ == "__main__":
    documents, ids = {}, set()
    for effort in ("low", "medium"):
        totals = Counter()
        for question in QUESTIONS:
            totals.update(verify_run(TRIAL / effort / question, documents, ids))
        print(effort, totals)
    assert len(ids) == 10 and len(documents) == 27
