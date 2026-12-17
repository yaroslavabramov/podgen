"""Offline pytest probe. Select one case and a new output directory per invocation.

From backend/, with PODGEN_TEST_DATABASE_URL pointing at an isolated migrated database:
PYTHONPATH=benchmarks:. python -m pytest 'benchmarks/test_episode_handoffs.py::test_handoffs[4]' \
  -p episode_operation_probe --episode-probe-output=../tmp/four
Use --episode-server-sql when pg_stat_statements.track=all. Add --episode-check-budgets
for document, handoff and audio cases. For the speech comparison use the test ID
benchmarks/test_episode_operation_scaling.py::test_complete_episode_audio_growth[256-31]
or select [610-8] or [6000-3]. Use one fresh output directory per case.
The whole measurement
includes export and the append control when present. For the original episode
boundary sum test_setup, http_prepare, run_* and completed_resume only.
"""

import hashlib
import json
from collections import Counter
from contextlib import nullcontext
from pathlib import Path

import pytest
from episode_sql import EpisodeSQL


def pytest_addoption(parser):
    parser.addoption("--episode-probe-output")
    parser.addoption("--episode-server-sql", action="store_true")
    parser.addoption("--episode-check-budgets", action="store_true")


def check_budgets(summary):
    phases = summary["phases"]
    metrics = summary["sql_by_phase"]
    if "render" in phases:
        # The fixed portion includes assembly and loading the source group.
        # The allowance per part includes separate submit, receipt and usage commits.
        [calls] = summary["provider_calls"]
        parts = calls["audio"]
        assert phases["render"]["sql_calls"] <= 160 + 100 * parts
        assert metrics["render"]["transactions"] <= 30 + 20 * parts
        assert not metrics["render"].get("repeated_reads")
        assert phases["completed_resume"]["sql_calls"] <= 4
        return
    invocations = [key for key in phases if key.startswith("run_")]
    if not invocations:
        # The fixture returns all three active downloads in the same event-loop turn.
        # Real, staggered downloads may need independent receipt transactions.
        [calls] = summary["provider_calls"]
        documents = calls["fetch"]
        total = phases["complete_episode_with_export_and_resume"]
        assert total["sql_calls"] <= 780 + 13 * documents
        assert sum(phase["transactions"] for phase in metrics.values()) <= 260 + 7 * documents
        return
    # Include setup, export, completed resume and the unrelated policy control.
    returns = len(invocations) - 1
    total = phases["complete_episode_with_export_and_resume"]
    # The first return reopens the run. Further returns reuse the same admission.
    statements = 820 if not returns else 1180 + 310 * (returns - 1)
    transactions = 280 if not returns else 410 + 113 * (returns - 1)
    assert total["sql_calls"] <= statements
    assert sum(phase["transactions"] for phase in metrics.values()) <= transactions
    # Startup and final assembly can hide a regression in repeated research.
    for n in range(1, returns):
        assert phases[f"run_{n}"]["sql_calls"] <= 300
        assert metrics[f"run_{n}"]["transactions"] <= 113
    assert phases["completed_resume"]["sql_calls"] <= 4
    for key in ("control_before", "control_after"):
        assert not metrics[key].get("expansion_replacements")
    assert phases["control_after"]["sql_calls"] == phases["control_before"]["sql_calls"]
    assert metrics["control_after"]["transactions"] == metrics["control_before"]["transactions"]


def _capture(monkeypatch, model):
    counts = Counter()
    original_count, original_submit = model.count, model.submit

    def count(body):
        counts["counting"] += 1
        return original_count(body)

    def submit(*args, **kwargs):
        reply = original_submit(*args, **kwargs)
        for item in json.loads(reply.body).get("output", []):
            if item.get("type") == "function_call":
                counts["tools"] += 1
        return reply

    monkeypatch.setattr(model, "count", count)
    monkeypatch.setattr(model, "submit", submit)
    return counts


@pytest.fixture(autouse=True)
def episode_probe(request, monkeypatch):
    destination = request.config.getoption("--episode-probe-output")
    enforce = request.config.getoption("--episode-check-budgets")
    if not destination:
        if enforce:
            raise pytest.UsageError("--episode-check-budgets requires --episode-probe-output")
        yield nullcontext
        return
    from podgen.runtime.evaluation.fact_source_experiment.measurements import MeasuredObjects, Measurements

    output = Path(destination)
    output.mkdir(parents=True, exist_ok=False)
    repo = request.getfixturevalue("repo")
    repo.objects = MeasuredObjects(repo.objects.root)
    # Exclude shared fixtures and web installation from the per-episode comparison.
    for name in ("scope", "web"):
        if name in request.fixturenames:
            request.getfixturevalue(name)
    measurement = Measurements(repo.database, repo.objects)
    captured = []
    original = request.module.setup_episode

    def setup(*args, **kwargs):
        result = original(*args, **kwargs)
        captured.append((result, _capture(monkeypatch, result[3])))
        return result

    monkeypatch.setattr(request.module, "setup_episode", setup)
    trace = EpisodeSQL(measurement, server=request.config.getoption("--episode-server-sql"))
    with trace.collect():
        with measurement.phase("complete_episode_with_export_and_resume"):
            yield trace.phase
        summary = trace.report()
    summary["provider_calls"] = []
    for index, (episode, counts) in enumerate(captured):
        _, runner, hosted, models, speech, fetcher = episode
        exa = getattr(runner.exa_client, "calls", ())
        summary["provider_calls"].append(
            dict(
                research=len(hosted.calls),
                generation=len(models.requests),
                counting=counts["counting"],
                tool_calls=counts["tools"],
                audio=len(speech.calls),
                fetch=len(fetcher.calls),
                exa=dict(Counter(action for action, _ in exa)),
            )
        )
        (output / f"requests-{index}.json").write_text(
            json.dumps(models.requests, ensure_ascii=False, indent=2)
        )
    summary["masters"] = [
        dict(sha256=hashlib.sha256(path.read_bytes()).hexdigest(), bytes=path.stat().st_size)
        for path in request.getfixturevalue("tmp_path").rglob("master.wav")
    ]
    (output / "metrics.json").write_text(json.dumps(summary, indent=2))
    if enforce:
        check_budgets(summary)
