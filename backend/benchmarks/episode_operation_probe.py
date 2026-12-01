"""Opt-in pytest probe for the complete current episode fixture.

Run test_episode_production.py::test_real_topic_to_native_reviews_audio_assembly_and_idempotent_export
with -p episode_operation_probe --episode-probe-output=/absolute/path, putting this
directory on PYTHONPATH. Use isolated migrated databases and sequential runs.
The normal product executes; provider responses and inference use the existing
explicit test doubles. These timings do not measure real model inference.
"""

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

import pytest


def pytest_addoption(parser):
    parser.addoption("--episode-probe-output")


@pytest.fixture(autouse=True)
def episode_probe(request, monkeypatch):
    destination = request.config.getoption("--episode-probe-output")
    if not destination:
        yield
        return
    from podgen.runtime.evaluation.fact_source_experiment.measurements import MeasuredObjects, Measurements

    repo = request.getfixturevalue("repo")
    repo.objects = MeasuredObjects(repo.objects.root)
    measurement = Measurements(repo.database, repo.objects)
    captured = []
    counted = []
    original = request.module.setup_episode

    def setup(*args, **kwargs):
        result = original(*args, **kwargs)
        captured.append(result)
        calls = []
        counted.append(calls)
        model = result[3]
        original_count = model.count

        def count(body):
            calls.append(body)
            return original_count(body)

        monkeypatch.setattr(model, "count", count)
        return result

    monkeypatch.setattr(request.module, "setup_episode", setup)
    from sqlalchemy import event

    sites = Counter()

    def observe(connection, cursor, statement, parameters, context, many):
        frames = []
        frame = sys._getframe(1)
        while frame is not None:
            filename = frame.f_code.co_filename
            if "/src/podgen/" in filename:
                frames.append(filename.split("/src/podgen/", 1)[1] + ":" + frame.f_code.co_name)
            frame = frame.f_back
        sites[(tuple(reversed(frames)), " ".join(statement.split()))] += 1

    event.listen(repo.database.engine, "before_cursor_execute", observe)
    try:
        with measurement.phase("complete_episode_with_export_and_resume"):
            yield
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", observe)
    output = Path(destination)
    output.mkdir(parents=True, exist_ok=False)
    summary = measurement.snapshot()
    summary["sql_sites"] = [
        dict(stack=list(stack), sql=sql, calls=n) for (stack, sql), n in sites.most_common()
    ]
    summary["provider_calls"] = [
        dict(
            research=len(hosted.calls),
            generation=len(models.requests),
            counting=len(counted[index]),
            audio=len(speech.calls),
            fetch=len(fetcher.calls),
        )
        for index, (_, _, hosted, models, speech, fetcher) in enumerate(captured)
    ]
    summary["masters"] = [
        dict(sha256=hashlib.sha256(path.read_bytes()).hexdigest(), bytes=path.stat().st_size)
        for path in request.getfixturevalue("tmp_path").rglob("master.wav")
    ]
    (output / "metrics.json").write_text(json.dumps(summary, indent=2))
    for index, (_, _, _, models, _, _) in enumerate(captured):
        (output / f"requests-{index}.json").write_text(
            json.dumps(models.requests, ensure_ascii=False, indent=2)
        )
