"""Opt-in complete-operation document and speech scaling with offline providers.

Select one case per output directory. The audio cases keep the script fixed
and change only the speech adapter's character budget.
"""

import pytest

from podgen.episodes.production import audio
from podgen.episodes.production.export import export
from podgen.episodes.production.prepare import prepare
from tests import episode_production_support as support
from tests.episode_production_support import setup_episode
from tests.source_acquisition_support import ARTICLE, Fetcher, document
from tests.support.episode_audio import LongScriptProvider

pytest_plugins = ["tests.conftest", "episode_operation_probe"]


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


@pytest.mark.parametrize(("characters", "parts"), [(6000, 3), (610, 8), (256, 31)])
def test_complete_episode_audio_growth(
    repo, scope, producer, monkeypatch, tmp_path, episode_probe, characters, parts
):
    render = audio.render

    def measured_render(*args, **kwargs):
        with episode_probe("render"):
            return render(*args, **kwargs)

    monkeypatch.setattr(audio, "render", measured_render)
    with episode_probe("prepare"):
        config, runner, hosted, models, speech, fetcher = setup_episode(
            repo, scope, producer, monkeypatch, models=LongScriptProvider(observations=31)
        )
        settings = config.settings.model_copy(update={"audio_max_part_characters": characters})
        config = config.model_copy(update={"knowledge_cutoff": "2026-12-15", "settings": settings})
        prepare(repo, scope[0], config)
    result = runner.run()
    assert result["status"] == "assembled" and len(speech.calls) == parts
    assert sum(request.text_characters for request in speech.calls) == 4565

    def calls():
        return len(hosted.calls), len(models.requests), len(speech.calls), len(fetcher.calls)

    counts = calls()
    with episode_probe("completed_resume"):
        assert runner.run() == result
    with episode_probe("export"):
        export(runner.journal, tmp_path / "episode")
    assert calls() == counts
    assert len(list((tmp_path / "episode").rglob("*.wav"))) == parts + 1
