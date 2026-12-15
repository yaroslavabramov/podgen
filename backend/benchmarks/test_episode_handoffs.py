"""Run one case per process with the episode_operation_probe plugin."""

from uuid import UUID

import pytest

from podgen.episodes.production.export import export
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.writing.hosts import ShowHosts
from tests.episode_production_support import setup_episode
from tests.factories import Factory
from tests.support.dialogue_recording import HOSTS
from tests.support.hour_recording import Recording, record_hour

pytest_plugins = ["tests.conftest", "tests.web.conftest", "episode_operation_probe"]


@pytest.mark.parametrize("followups", [0, 1, 2, 4])
def test_handoffs(web, repo, scope, producer, show_body, monkeypatch, tmp_path, episode_probe, followups):
    phase = episode_probe
    with phase("test_setup"):
        episode = setup_episode(
            repo,
            scope,
            producer,
            monkeypatch,
            hosts=ShowHosts.model_validate(HOSTS),
            models=Recording(followups),
        )
    result = record_hour(web, show_body, episode, phase=phase)
    _, runner, hosted, models, speech, _ = episode
    before = (len(hosted.calls), len(models.requests), len(speech.calls), len(runner.exa_client.calls))
    with phase("export"):
        assert export(runner.journal, tmp_path / "episode")["state"] == "assembled"

    # Replay the same historical read with a cold owner on either side of an unrelated append.
    def attempts():
        journal = EvaluationJournal(repo, scope[0])
        return journal.attempts(UUID(result["progress"]["writing_run_id"]), "plan")

    with phase("control_before"):
        original = attempts()
        assert original
    with phase("control_append"):
        Factory(repo, *scope, producer).make("Policy", dict(policy_kind="audio", rules={"unrelated": True}))
    with phase("control_after"):
        assert attempts() == original
    assert before == (
        len(hosted.calls),
        len(models.requests),
        len(speech.calls),
        len(runner.exa_client.calls),
    )
