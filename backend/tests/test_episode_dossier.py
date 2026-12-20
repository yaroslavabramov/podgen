"""The selected brief survives preparation retries, including the parent/child crash window."""

import pytest

from podgen.domain.errors import Conflict
from podgen.episodes.production import dossier
from podgen.episodes.production.prepare import prepare
from podgen.episodes.production.topic import initial_research, initial_research_id
from podgen.research.hosted.journal import ResearchJournal
from podgen.research.hosted.provider import prepare as request
from tests import FIXTURES
from tests.episode_production_support import setup_episode

ORIGINAL = (FIXTURES / "episode-research-v1.md").read_text()


def test_repair_incomplete_preparation_keeps_original_choice(repo, scope, producer, monkeypatch):
    config, runner, hosted, *_ = setup_episode(repo, scope, producer, monkeypatch)
    config = config.model_copy(
        update={"settings": config.settings.model_copy(update={"research_instructions": ORIGINAL})}
    )
    project = scope[0]
    runner.journal.prepare(config)
    child = ResearchJournal(repo, project, initial_research_id(config))
    # Simulate concurrent ownership of the child and a new default appearing before retry.
    with child.lock(), pytest.raises(Conflict, match="hosted_research_run_busy"):
        prepare(repo, project, config)
    assert not child.get("manifest")
    monkeypatch.setattr(dossier, "select", lambda _: "future-default")
    parent = prepare(repo, project, config)
    manifest = child.get("manifest")
    assert manifest["config"]["instructions"] == ORIGINAL
    assert manifest["request"] == request(initial_research(config, progress=parent["progress"]))
    assert prepare(repo, project, config) == parent
    assert child.get("manifest") == manifest
    assert not hosted.calls
