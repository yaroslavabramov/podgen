"""Check actual request differences, without submitting anything to a provider."""

from podgen.episodes.production.topic import initial_research
from podgen.research.hosted.provider import prepare
from podgen.web.config import WebConfig
from podgen.writing.behavior import resolve_behavior
from podgen.writing.research_materials.runtime_instructions import attach

from audit import ARCHIVE, HERE, RUNS, TMP, load, payload, run


def first(case):
    return load(
        run(case) / ("plan-first.json" if case == "base60" else "first-request.json")
    )


def differences(a, b):
    return {k for k in a.keys() | b.keys() if a.get(k) != b.get(k)}


def check_shortlist():
    control = load(TMP / "2026-12-05-joint-dossiers/60/plan-wire-0.json")
    trial = load(TMP / "2026-12-06-two-step/60/plan-wire-0.json")
    assert differences(control, trial) == {"input", "metadata"}
    data = payload(trial)
    shortlist = data.pop("reporting_shortlist")
    assert data == payload(control)
    assert len(shortlist["options"]) == 9 and len(shortlist["unconfirmed_leads"]) == 5
    assert all("reporting_shortlist" not in payload(first(k)) for k in RUNS)


def instruction(item):
    return item["input"].split("User payload:", 1)[0].strip()


def check_initial_research():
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
    template = HERE.parents[1] / "operator/editorial-judgment/research-stories.md"
    assert instruction(broad) == template.read_text().strip()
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

        assert instruction(old) == instruction(body) != instruction(broad)
        print(preset, body["agent"], instruction(body).splitlines()[4][:77])


def check_planners():
    # Group by the entire instruction string. Tool declarations are checked separately.
    groups = {}
    for k in RUNS:
        groups.setdefault(first(k)["instructions"], set()).add(k)
    assert groups == {
        first("base60")["instructions"]: {"base30", "base60"},
        first("openG")["instructions"]: {"openG", "openE", "openV"},
        first("cheapE")["instructions"]: {"cheapE", "E", "G", "V", "R"},
    }
    preview = load(TMP / "2026-12-13-open-selection/product-preview.json")
    assert differences(preview, first("openG")) == {"metadata"}
    for text, cases in groups.items():
        print(sorted(cases), text.splitlines()[2])
    for a, b in [("base60", "openG"), ("openE", "cheapE")]:
        delta = differences(first(a), first(b))
        assert delta - {"metadata"} == {"instructions"}
        print(a, b, sorted(delta))
    actual = load(TMP / "2026-12-14-planner-search/final.json")
    assert differences(first("R"), actual) == {"metadata", "instructions", "tools"}
    for turn in (1, 2):
        short = load(TMP / f"2026-12-14-planner-search/{turn}.request.json")
        assert differences(actual, short) == {"metadata", "input", "max_output_tokens"}
    live = resolve_behavior().instructions("plan", "solo", sources="research")
    assert attach(live.body) == actual["instructions"]
    assert actual["instructions"] not in groups
    assert "reporting_shortlist" not in payload(actual)
    print("Current planner matches the two-turn probe only.")


if __name__ == "__main__":
    check_shortlist()
    check_initial_research()
    check_planners()
