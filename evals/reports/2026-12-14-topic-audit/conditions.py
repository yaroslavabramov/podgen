"""Check actual request differences, without submitting anything to a provider."""

from podgen.episodes.production.topic import initial_research
from podgen.research.hosted.provider import prepare
from podgen.web.config import WebConfig

from audit import ARCHIVE, TMP, load, run


def first(case):
    return load(
        run(case) / ("plan-first.json" if case == "base60" else "first-request.json")
    )


def differences(a, b):
    return {k for k in a.keys() | b.keys() if a.get(k) != b.get(k)}


def compare():
    old = load(ARCHIVE / "16f464fd-f114-5dc5-a74a-df76702689da.json")["body"]
    # Only this earlier pair held both the question and the requested duration fixed.
    extended = load(TMP / "2026-12-05-research-breadth/research/request.json")["body"]
    assert differences(old, extended) == {"input"}
    addition = next(
        line
        for line in extended["input"].splitlines()
        if line.startswith("Match the breadth")
    )
    assert extended["input"].replace(addition + "\n\n", "") == old["input"]
    broad = load(TMP / "2026-12-14-gemini-focus/gemini/request.json")["body"]
    assert broad == load(ARCHIVE / "5393d023-f6f4-5805-b32e-b949c5058db6.json")["body"]
    installation = WebConfig.load(TMP / "web-live/installation.json")
    for preset in ("dialogue", "solo"):
        config = installation.presets[preset].config.model_copy(
            update={
                "topic": "Как в разных культурах и эпохах относились к минету?",
                "target_seconds": 3600,
                "min_seconds": 3240,
                "max_seconds": 3960,
            }
        )
        body = prepare(initial_research(config))["body"]
        assert body == load(ARCHIVE / (preset + ".json"))["body"]
        assert differences(body, broad) == {"input"}

        def instruction(item):
            return item["input"].split("User payload:", 1)[0].strip()

        assert instruction(old) == instruction(body) != instruction(broad)
        print(preset, body["agent"], instruction(body).splitlines()[4][:77])
    for a, b in [("base60", "openG"), ("openE", "cheapE")]:
        delta = differences(first(a), first(b))
        assert delta - {"metadata"} == {"instructions"}
        print(a, b, sorted(delta))
    for k in ["G", "E", "V"]:
        assert first(k)["instructions"] == first("R")["instructions"]
    actual = load(TMP / "2026-12-14-planner-search/final.json")
    short = load(TMP / "2026-12-14-planner-search/1.request.json")
    assert differences(first("R"), actual) == {"metadata", "instructions", "tools"}
    assert differences(actual, short) == {"metadata", "input", "max_output_tokens"}
    print("Opening of the planner instructions", actual["instructions"].splitlines()[2])


if __name__ == "__main__":
    compare()
