"""Tally only successful calls with their actual token receipts, plus separate failure counts."""

import gzip
import json
from collections import Counter
from statistics import median

from calls import OUT, encode, key, load

RATES = {"voyage": 0.12, "rerank-3": 0.05, "small": 0.02, "large": 0.13, "gemini": 0.20}


def counts(provider):
    states = Counter()
    tokens = 0
    times = []
    read = written = 0
    for d in (OUT / provider).iterdir():
        events = [load(f) for f in d.glob("*.json")]
        for info in events:
            states[info["status"]] += 1
            read += info["output_bytes"]
            written += info["input_bytes"]
        assert not (d / "pending").exists(), d
        success = [event for event in events if 200 <= event["status"] < 300]
        if not success:
            continue
        assert len(success) == 1
        times.append(success[0]["seconds"])
        raw = gzip.decompress((d / "response.gz").read_bytes())
        assert key(raw) == success[0]["sha"]
        if provider in RATES:
            body = json.loads(raw)
            tokens += (
                body["usageMetadata"]["promptTokenCount"]
                if provider == "gemini"
                else body["usage"]["total_tokens"]
            )
    return {
        "post": states,
        "tokens": tokens,
        "usd": tokens * RATES.get(provider, 0) / 1e6,
        "median": median(times) if times else None,
        "bytes_in": written,
        "bytes_out": read,
    }


if __name__ == "__main__":
    results = {}
    for k in [*RATES, "uploads", "stores", "hosted"]:
        if (OUT / k).exists():
            results[k] = counts(k)
            print(k, results[k], flush=True)
    (OUT / "totals.json").write_bytes(encode(results))
