"""Offline pytest probe. Select one case and a new output directory per invocation.

From backend/, with PODGEN_TEST_DATABASE_URL pointing at an isolated migrated database:
PYTHONPATH=benchmarks:. python -m pytest 'benchmarks/test_episode_handoffs.py::test_handoffs[4]' \
  -p episode_operation_probe --episode-probe-output=../tmp/four
Add --episode-server-sql when pg_stat_statements.track=all. The whole measurement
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
    if not destination:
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
