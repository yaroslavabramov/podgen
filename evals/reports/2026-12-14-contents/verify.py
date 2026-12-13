"""Replay the saved Contents comparison without API credentials or a database."""

import hashlib
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path
from urllib.parse import unquote

from podgen.research.line.engine import normalized

TMP = Path(__file__).resolve().parents[3] / "tmp"
ROOT = TMP / "2026-12-14-contents"
LONG = TMP / "2026-12-13-research-long"
OLD = TMP / "2026-12-13-geography"


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def extract(folder, dossier, reused):
    pages = dict(reused)
    receipts = []
    cost = Decimal(0)
    for batch in sorted(folder.glob("*/intent.json")):
        intent = read(batch)
        raw = batch.parent / "response.raw"
        receipt = read(batch.parent / "receipt.json")
        assert receipt["status"] == 200 and receipt["hash"] == sha(raw)
        assert intent["source"] == sha(dossier)
        payload = read(raw)
        request = intent["request"]
        assert request["text"] is True
        urls = set(request["urls"])
        assert not urls.intersection(pages)
        assert urls == {s["id"] for s in payload["statuses"]}
        # Some publication IDs point to Exa's library. Bind the source by URL.
        bodies = {item["url"]: item["text"] for item in payload["results"]}
        assert set(bodies) == {
            s["id"] for s in payload["statuses"] if s["status"] == "success"
        }
        pages.update({u: bodies.get(u, "") for u in urls})
        receipts.append(receipt)
        cost += Decimal(str(payload["costDollars"]["total"]))
    elapsed = max(m["end"] for m in receipts) - min(m["start"] for m in receipts)
    print(folder, len(receipts), "HTTP", cost, "USD", round(elapsed, 2), "s")
    return pages


def compare(name):
    dossier = LONG / name / "result.json"
    packet = read(OLD / name / "author.json")["content"]
    sources = packet["sources"]
    hashes = {doc["key"]: doc["sha256"] for doc in packet["documents"]}
    used = read(OLD / name / "reach.json")["plan"]["documents"]
    if name == "valyu-standard":
        records = read(dossier)["sources"]
        urls = [s["url"] for s in records]
        pages = extract(ROOT / "exa", dossier, {})
    else:
        urls = [
            c["url"]
            for g in read(dossier)["output"]["grounding"]
            for c in g["citations"]
        ]
        old = TMP / "2026-12-14-exa-line"
        reused = {
            r["url"]: r["text"]
            for f in old.glob("*/*/contents.raw")
            for r in read(f)["results"]
            if r["url"] in urls
        }
        assert len(reused) == 2
        pages = extract(ROOT / name / "exa", dossier, reused)
    assert set(urls) == set(pages) and len(urls) == len(sources) == len(pages)
    stats = Counter()
    for s in sources:
        i = s["report_number"] - 1
        url = urls[i]
        assert unquote(s["reported_url"]) == unquote(url)
        native = ""
        if key := s["document"]:
            f = ROOT / name / "native" / (key + ".txt")
            assert sha(f) == hashes[key]
            native = f.read_bytes().decode()
        exa = pages[url]
        stats.update(
            native=bool(native),
            exa=bool(exa),
            union=bool(native or exa),
            exa_only=bool(exa and not native),
            native_only=bool(native and not exa),
        )
        if s["source_id"] in used:
            stats.update(used=1, used_with_exa=bool(exa))
        if name != "valyu-standard":
            continue
        assert i + 1 == records[i]["source_id"]
        locations = records[i]["locations"]
        queries = [normalized(q["excerpt"]) for q in locations if q.get("excerpt")]
        assert queries and all(queries)
        stats.update(locations=len(locations), excerpts=len(queries))
        matches = []
        for label, text in (("native", native), ("exa", exa)):
            body = normalized(text)
            hits = {j for j, q in enumerate(queries) if q in body}
            stats[label + "_hits"] += len(hits)
            stats[label + "_matched_pages"] += bool(hits)
            matches.append(hits)
        stats["union_hits"] += len(matches[0] | matches[1])
        stats["union_matched_pages"] += bool(matches[0] | matches[1])
        if s["status"] != "available":
            stats.update(
                fallback_attempts=1,
                fallback_returned=bool(exa),
                fallback_gained=len(matches[1] - matches[0]),
            )
    print(name, stats)
    return stats


if __name__ == "__main__":
    denied = ROOT / "valyu/0"
    assert read(denied / "receipt.json")["status"] == 402
    assert read(denied / "response.raw")["code"] == "insufficient_credits"
    a = compare("valyu-standard")
    assert (a["native_hits"], a["exa_hits"], a["excerpts"]) == (83, 109, 229)
    b = compare("exa-medium")
    assert (b["native"], b["exa"]) == (16, 25)
