"""A listening review must stay bound to the master that supplied its time ranges."""

from dataclasses import replace
from uuid import UUID, uuid4, uuid5

import pytest

from podgen.episodes.production import review
from podgen.episodes.production.prepare import prepare
from podgen.runtime.evaluation.audio.local_replacement.contracts import prefix as proposal_prefix
from podgen.web import content
from podgen.web.context import SESSION_COOKIE
from podgen.web.funding import Funding
from podgen.web.identity import sessions
from tests.episode_production_support import setup_episode
from tests.support.episode_audio import LongScriptProvider, Recognizer

from .browser import client, login, prefix
from .funding_support import policy, verified
from .support import workspace


class TwoFindings(Recognizer):
    """Mishear both occurrences in the verification retake, one in each sentence."""

    def submit(self, request, body, credential):
        receipt = super().submit(request, body, credential)
        if len(self.calls) == 2:
            return replace(receipt, body=receipt.body.replace(b"chronology", b"calendar"))
        return receipt


def test_hosted_findings_schema_has_optional_input_and_required_output_revision(platform):
    schema = platform.openapi()
    operation = schema["paths"]["/api/workspaces/{project_id}/episodes/{identity}/findings"]["get"]
    parameter = next(p for p in operation["parameters"] if p["name"] == "revision")
    assert parameter["in"] == "query" and not parameter["required"]
    assert {"revision", "max_repair_candidates"} <= set(
        schema["components"]["schemas"]["Findings"]["required"]
    )


def test_repair_limit_accounts_for_both_provider_actions_and_combined_exposure(operator):
    config = operator.config
    assert Funding(None).repair_limit(config) == 0
    assert Funding(policy(max_repair_candidates=50, max_repair_usd="37.50")).repair_limit(config) == 50
    assert Funding(policy(max_repair_usd="1.499999999")).repair_limit(config) == 1
    assert Funding(policy(max_repair_usd="0.749999999")).repair_limit(config) == 0
    for action in ("audio_replacement", "audio_localization"):
        terms = policy()
        terms.limits.max_dispatches[action] = 4
        assert Funding(terms).repair_limit(config) == 4
        terms.variable_costs[action] = "0.01"
        assert Funding(terms).repair_limit(config) == 0
        del terms.variable_costs[action]
        assert Funding(terms).repair_limit(config) == 0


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
        recognizer = TwoFindings(repo, project, runner, config.run_id, misheard=True)
        runner.recognition_transport = recognizer
        prepare(repo, project, config)
        row = runner.run()
        assert row["status"] == "assembled"
        episode = f"{root}/episodes/{config.run_id}"
        path = episode + "/findings"
        revision = row["revision"]
        platform.state.funding.policy.limits.max_repair_usd = "1.49"
        result = browser.get(path, params=dict(revision=revision))
        assert result.status_code == 200, result.text
        initial = result.json()
        assert initial["revision"] == revision
        assert initial["max_repair_candidates"] == 1
        assert browser.get(path).json() == initial
        candidate, omitted = [c["id"] for c in initial["candidates"] if c["route"] == "user_confirmation"]
        command = dict(command_id=str(uuid4()), operation="repair", expected_revision=revision)
        quote = episode + "/commands/quote"
        assert browser.post(quote, json=dict(command, candidate_ids=[candidate])).status_code == 200
        rejected = browser.post(quote, json=dict(command, candidate_ids=[candidate, omitted]))
        assert rejected.status_code == 422 and rejected.json()["code"] == "funding_limit_exceeded"
        _, audio, verification, _ = review.context(repo, project, row)
        proposal = uuid5(config.run_id, f"episode-repair:{verification['final_audit_id']}:{candidate}")
        recognizer.spliced = lambda: audio.get(proposal_prefix(proposal) + ":proposal")["payload"]
        original = content.findings

        def repair_during_read(*args, **kwargs):
            old = original(*args, **kwargs)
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
            stale.setattr(
                content, "findings", lambda *a, **kw: pytest.fail("Projected an obsolete recording")
            )
            assert browser.get(path, params=dict(revision=revision)).status_code == 409
        current = runner.journal.read()["revision"]
        response = browser.get(path, params=dict(revision=current))
        assert response.status_code == 200, response.text
        repaired = response.json()
        assert repaired["revision"] == current > revision
        assert repaired["max_repair_candidates"] == 1
        assert repaired["can_repair_new_takes"] and not repaired["matches_current_master"]
        assert repaired["repairs"][0]["candidate_id"] == candidate
        assert "proposal_id" not in repaired["repairs"][0] and "repair_master_id" not in repaired
        retry = dict(command_id=str(uuid4()), operation="repair", expected_revision=current)
        assert browser.post(quote, json=dict(retry, candidate_ids=[candidate])).status_code == 200
        rejected = browser.post(quote, json=dict(retry, candidate_ids=[omitted]))
        assert (
            rejected.status_code == 409
            and rejected.json()["code"] == "episode_repair_requires_current_replacement"
        )

        def logout_during_read(*args, **kwargs):
            projected = original(*args, **kwargs)
            sessions.logout(database, session)
            return projected

        monkeypatch.setattr(content, "findings", logout_during_read)
        assert browser.get(path, params=dict(revision=current)).status_code == 404
