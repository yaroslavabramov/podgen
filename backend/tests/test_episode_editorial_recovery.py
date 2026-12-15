"""Operator admission preserves native reviews and paid work, with one atomic third pass."""

import pytest

from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.episodes.production.editorial_recovery import authorize
from podgen.persistence.database import query
from podgen.runtime.evaluation.journal import EvaluationJournal
from tests.episode_production_support import prepare_archived_episode, setup_episode
from tests.support.episode_editorial_recovery import UnresolvedProvider


def exhausted(repo, scope, producer, monkeypatch):
    models = UnresolvedProvider()
    config, runner, hosted, _, speech, fetcher = setup_episode(
        repo, scope, producer, monkeypatch, models=models
    )
    prepare_archived_episode(repo, scope[0], config)
    with pytest.raises(ContractError, match="independent_review_revision_limit_exhausted"):
        runner.run()
    assert runner.journal.read()["progress"]["revisions_used"] == 2
    return runner, hosted, models, speech, fetcher


def test_explicit_continuation_reaches_audio_without_repeating_research_plan_or_draft(
    repo, scope, producer, monkeypatch
):
    runner, hosted, models, speech, fetcher = exhausted(repo, scope, producer, monkeypatch)
    stopped = runner.journal.read()
    before = (len(hosted.calls), len(models.requests), len(speech.calls), len(fetcher.calls))
    options = dict(
        expected_revision=stopped["revision"],
        reason="Finish the remaining local correction.",
        additional_input=600000,
        additional_output=60000,
    )
    admitted = authorize(runner.journal, **options)
    assert admitted == authorize(runner.journal, **options)  # stale revision is an exact replay
    assert before == (len(hosted.calls), len(models.requests), len(speech.calls), len(fetcher.calls))
    with pytest.raises(Conflict, match="authorization_changed"):
        authorize(runner.journal, **dict(options, reason="Different authorization"))
    models.allow_finish = True
    result = runner.run()
    assert result["status"] == "assembled" and result["progress"]["revisions_used"] == 3
    assert len(hosted.calls) == before[0] and len(fetcher.calls) == before[3]
    assert len(speech.calls) == 1
    assert {body["metadata"]["podgen_stage"] for body in models.requests[before[1] :]} == {
        "revise-1",
        "reader-review-1",
        "fact-review-1",
    }
    journal = EvaluationJournal(repo, scope[0])
    assert (
        journal.manifest(result["progress"]["writing_run_id"])["editorial_continuation"][
            "revisions_completed_before"
        ]
        == 2
    )
    count = len(models.requests), len(speech.calls)
    assert runner.run() == result
    assert count == (len(models.requests), len(speech.calls))


def test_continuation_rejects_stale_state_and_lost_membership(repo, scope, producer, monkeypatch):
    runner, _, models, _, _ = exhausted(repo, scope, producer, monkeypatch)
    stopped = runner.journal.read()
    options = dict(
        expected_revision=stopped["revision"],
        reason="Finish the remaining local correction.",
        additional_input=600000,
    )
    with pytest.raises(Conflict, match="episode_changed"):
        authorize(runner.journal, **dict(options, expected_revision=stopped["revision"] - 1))
    with runner.journal.lock(), pytest.raises(Conflict, match="busy"):
        authorize(runner.journal, **options)
    with repo.database.transaction() as tx:
        query(
            tx, "DELETE FROM project_members WHERE project_id=:p AND actor_id=:a", p=scope[0], a=repo.actor_id
        )
    before = len(models.requests)
    with pytest.raises(AccessDenied):
        authorize(runner.journal, **options)
    assert len(models.requests) == before
