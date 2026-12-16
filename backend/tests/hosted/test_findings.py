"""A listening review must stay bound to the master that supplied its time ranges."""

from uuid import UUID, uuid5

import pytest

from podgen.episodes.production import review
from podgen.episodes.production.prepare import prepare
from podgen.runtime.evaluation.audio.local_replacement.contracts import prefix as proposal_prefix
from podgen.web import content
from podgen.web.context import SESSION_COOKIE
from podgen.web.identity import sessions
from tests.episode_production_support import setup_episode
from tests.support.episode_audio import LongScriptProvider, Recognizer

from .browser import client, login, prefix
from .funding_support import verified
from .support import workspace


def test_hosted_findings_schema_has_optional_input_and_required_output_revision(platform):
    schema = platform.openapi()
    operation = schema["paths"]["/api/workspaces/{project_id}/episodes/{identity}/findings"]["get"]
    parameter = next(p for p in operation["parameters"] if p["name"] == "revision")
    assert parameter["in"] == "query" and not parameter["required"]
    assert "revision" in schema["components"]["schemas"]["Findings"]["required"]


def test_hosted_findings_bind_the_listening_revision(platform, issuer, database, producer, monkeypatch):
    with client(platform) as browser:
        root = prefix(login(browser, issuer))
        session = browser.cookies[SESSION_COOKIE]
        store = workspace(database, platform.state.objects, session)
        repo, project = store.repo, store.project
        config, runner, _, _, speech, _ = setup_episode(
            repo, (project, None), producer, monkeypatch, models=LongScriptProvider(), enable_browser=False
        )
        settings = verified(config, monkeypatch).settings.model_copy(
            update=dict(audio_max_part_characters=256)
        )
        config = config.model_copy(update=dict(settings=settings))
        recognizer = Recognizer(repo, project, runner, config.run_id, misheard=True)
        runner.recognition_transport = recognizer
        prepare(repo, project, config)
        row = runner.run()
        assert row["status"] == "assembled"
        path = f"{root}/episodes/{config.run_id}/findings"
        revision = row["revision"]
        result = browser.get(path, params=dict(revision=revision))
        assert result.status_code == 200, result.text
        initial = result.json()
        assert initial["revision"] == revision
        assert browser.get(path).json() == initial
        candidate = next(c["id"] for c in initial["candidates"] if c["route"] == "user_confirmation")
        _, audio, verification, _ = review.context(repo, project, row)
        proposal = uuid5(config.run_id, f"episode-repair:{verification['final_audit_id']}:{candidate}")
        recognizer.spliced = lambda: audio.get(proposal_prefix(proposal) + ":proposal")["payload"]
        original = content.findings

        def repair_during_read(*args):
            old = original(*args)
            with runner.journal.lock():
                review.repair(
                    repo, project, runner.journal, [UUID(candidate)], speech, recognizer, "Misheard"
                )
            return old

        with monkeypatch.context() as race:
            race.setattr(content, "findings", repair_during_read)
            conflict = browser.get(path)
            assert conflict.status_code == 409 and conflict.json() == {
                "code": "episode_master_changed_reload_before_playback"
            }
        with monkeypatch.context() as stale:
            stale.setattr(content, "findings", lambda *_: pytest.fail("Projected an obsolete recording"))
            assert browser.get(path, params=dict(revision=revision)).status_code == 409
        current = runner.journal.read()["revision"]
        response = browser.get(path, params=dict(revision=current))
        assert response.status_code == 200, response.text
        repaired = response.json()
        assert repaired["revision"] == current > revision
        assert repaired["can_repair_new_takes"] and not repaired["matches_current_master"]
        assert repaired["repairs"][0]["candidate_id"] == candidate
        assert "proposal_id" not in repaired["repairs"][0] and "repair_master_id" not in repaired

        def logout_during_read(*args):
            projected = original(*args)
            sessions.logout(database, session)
            return projected

        monkeypatch.setattr(content, "findings", logout_during_read)
        assert browser.get(path, params=dict(revision=current)).status_code == 404
