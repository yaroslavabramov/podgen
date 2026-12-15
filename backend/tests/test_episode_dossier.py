"""The selected brief survives preparation retries, including the parent/child crash window."""

from hashlib import sha256
from uuid import uuid4

import pytest

from podgen.domain.errors import Conflict, ContractError
from podgen.episodes.production import dossier
from podgen.episodes.production.contracts import ProductionConfig
from podgen.episodes.production.prepare import prepare
from podgen.episodes.production.topic import initial_research, initial_research_id
from podgen.persistence.database import query
from podgen.research.hosted.journal import ResearchJournal
from podgen.research.hosted.provider import prepare as request
from tests import FIXTURES
from tests.episode_production_support import setup_episode
from tests.support.show_hosts import hosts, settings

ORIGINAL = (FIXTURES / "episode-research-v1.md").read_text()


@pytest.mark.parametrize("dialogue", [False, True])
def test_fresh_commission_updates_stock_presets_only(dialogue):
    config = ProductionConfig(
        run_id=uuid4(),
        topic="How did the transatlantic cable work?",
        settings=settings().model_copy(update={"research_instructions": ORIGINAL}),
        **({"format": "dialogue", "hosts": hosts()} if dialogue else {}),
    )
    saved = config.model_dump(mode="json")
    current = initial_research(config)
    # This version is the exact evaluated research task. Changes require a new version.
    assert sha256(current.instructions.encode()).hexdigest() == (
        "63e62ce8999a6a1d621af3cc7eade45b5bb39d2276aa4531c818a6b3fa3a9629"
    )
    original = initial_research(config, progress={})
    assert original.instructions == ORIGINAL
    assert (
        request(current)["body"]["input"].partition("User payload:")[2]
        == (request(original)["body"]["input"].partition("User payload:")[2])
    )
    assert current.run_id == original.run_id
    assert config.model_dump(mode="json") == saved
    custom = ORIGINAL + "Prefer the specified archives."
    saved["settings"]["research_instructions"] = custom
    assert initial_research(ProductionConfig.model_validate(saved)).instructions == custom
    del saved["settings"]["research_instructions"]
    assert initial_research(ProductionConfig.model_validate(saved)) == current
    with pytest.raises(ContractError, match="brief_version_unknown"):
        initial_research(config, progress={dossier.KEY: "unknown"})


@pytest.mark.parametrize("archived", [False, True])
def test_repair_incomplete_preparation_keeps_original_choice(repo, scope, producer, monkeypatch, archived):
    config, runner, hosted, *_ = setup_episode(repo, scope, producer, monkeypatch)
    config = config.model_copy(
        update={"settings": config.settings.model_copy(update={"research_instructions": ORIGINAL})}
    )
    project = scope[0]
    runner.journal.prepare(config)
    child = ResearchJournal(repo, project, initial_research_id(config))
    if archived:
        with repo.database.transaction() as tx:
            query(
                tx,
                """UPDATE episode_production_runs SET progress = progress - :key
                WHERE project_id=:project AND run_id=:run""",
                key=dossier.KEY,
                project=project,
                run=config.run_id,
            )
    # Simulate concurrent ownership of the child and a new default appearing before retry.
    with child.lock(), pytest.raises(Conflict, match="hosted_research_run_busy"):
        prepare(repo, project, config)
    assert not child.get("manifest")
    monkeypatch.setattr(dossier, "select", lambda _: "future-default")
    parent = prepare(repo, project, config)
    manifest = child.get("manifest")
    expected = ORIGINAL if archived else dossier.instructions(dossier.CURRENT)
    assert manifest["config"]["instructions"] == expected
    assert manifest["request"] == request(initial_research(config, progress=parent["progress"]))
    assert prepare(repo, project, config) == parent
    assert child.get("manifest") == manifest
    assert not hosted.calls
