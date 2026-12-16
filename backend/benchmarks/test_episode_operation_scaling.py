"""Opt-in complete-operation document growth probe; all providers are explicit doubles.

Run with episode_operation_probe, selecting one document count per output directory.
This is an operation-cost measurement, not an editorial or real-provider evaluation.
"""

import pytest

from podgen.episodes.production.export import export
from podgen.episodes.production.prepare import prepare
from tests import episode_production_support as support
from tests.episode_production_support import setup_episode
from tests.source_acquisition_support import ARTICLE, Fetcher, document

pytest_plugins = ["tests.conftest"]


@pytest.mark.parametrize("documents", [1, 8, 32])
def test_complete_episode_document_growth(repo, scope, producer, monkeypatch, tmp_path, documents):
    links = [
        ("https://example.com/article" if index == 0 else f"https://example.com/article-{index}")
        for index in range(documents)
    ]
    report = support.REPORT.split("**Sources:**", 1)[0] + "**Sources:**\n"
    report += "".join(f"{11 + i}. [Document {i}]({url})\n" for i, url in enumerate(links))
    monkeypatch.setattr(support, "REPORT", report)
    retained = {
        url: document(ARTICLE if i == 0 else ARTICLE + f" Document identity {i}.", url=url)
        for i, url in enumerate(links)
    }
    monkeypatch.setattr(support, "Fetcher", lambda: Fetcher(retained))
    config, runner, hosted, models, speech, fetcher = setup_episode(repo, scope, producer, monkeypatch)
    # Run the same commission even if repeated samples span midnight UTC.
    config = config.model_copy(update={"knowledge_cutoff": "2026-12-15"})
    prepare(repo, scope[0], config)
    result = runner.run()
    assert result["phase"] == result["status"] == "assembled"
    assert len(fetcher.calls) == documents
    assert len(hosted.calls) == len(speech.calls) == 1
    # The two qualification readings each add one request to the 15-turn fixture.
    stages = [r["metadata"]["podgen_stage"] for r in models.requests]
    assert len(stages) == 17
    assert stages.count("plan-qualifications") == stages.count("plan-qualifications-revised") == 1
    assert runner.run() == result
    export(runner.journal, tmp_path / "episode")
    assert runner.run() == result
    assert len(fetcher.calls) == documents and len(models.requests) == len(stages)
