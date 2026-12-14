"""Check the two model-facing interfaces and actual tool choices offline against the local traces."""

import json
from collections import Counter
from pathlib import Path

from choice import split

ROOT = Path(__file__).resolve().parents[3] / "tmp"
RUN = ROOT / "2026-12-14-search-choice"


def load(name):
    return json.loads((RUN / name).read_bytes())


def main():
    control = json.loads(
        (ROOT / "2026-12-14-planner-search/1.request.json").read_bytes()
    )
    first = load("1.request.json")
    expected = split(control)
    expected["metadata"] = first["metadata"]
    assert first == expected
    counts = Counter()
    for n in range(1, 4):
        request = load(f"{n}.request.json")
        assert request["tools"] == first["tools"] and request["tool_choice"] == "auto"
        response = load(f"{n}.response.json")
        assert response["status"] == "completed"
        calls = [x for x in response["output"] if x["type"] == "function_call"]
        counts.update(c["name"] for c in calls)
        if n == 3:
            assert [c["name"] for c in calls] == ["request_research"]
            assert not (RUN / "3.results.json").exists()
            break
        next_input = load(f"{n + 1}.request.json")["input"]
        results = load(f"{n}.results.json")
        for call, row, output in zip(
            calls, results, next_input[-len(results) :], strict=True
        ):
            assert call["name"] == row["name"]
            assert json.loads(call["arguments"]) == row["arguments"]
            assert call["call_id"] == output["call_id"]
            assert row["result"] == json.loads(output["output"])
            assert "error" not in row["result"]
    assert counts == {
        "search_by_meaning": 3,
        "find_in_sources": 2,
        "read_source": 14,
        "request_research": 1,
    }
    print(counts)


if __name__ == "__main__":
    main()
