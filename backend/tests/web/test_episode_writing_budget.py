"""A paid episode continues after explicit budget authorization using the same writing run."""

from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest

from podgen.episodes.production import budget_recovery, providers
from podgen.episodes.production.journal import ProductionJournal
from podgen.runtime.evaluation import cost_budget
from podgen.runtime.evaluation.contracts import RunFailure
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.evaluation.total_input_recovery import COST_FAILURE, effective_cost_limit
from podgen.web.commands import execute
from podgen.web.config import Preset
from podgen.web.worker import Worker
from tests.episode_production_support import setup_episode
from tests.test_run_cost_budget_runtime import expected_cost


def test_budget_stop_and_concurrent_paid_continuation(web, repo, scope, producer, monkeypatch, show_body):
    client, store, config, _ = web
    production, _, research, model, speech, _ = setup_episode(repo, scope, producer, monkeypatch)
    preset = Preset("budget", "Budget", production)
    config.presets[preset.id] = preset
    monkeypatch.setattr(cost_budget, "LIMIT_USD", "0.85")
    monkeypatch.setattr(providers, "credentials", lambda *args: None)
    monkeypatch.setattr(providers, "research_provider", lambda _: research)
    monkeypatch.setattr(providers, "model_provider", lambda _: model)
    monkeypatch.setattr(providers, "audio_transport", lambda: speech)
    monkeypatch.setattr(providers, "recognition_transport", lambda _: None)

    show = client.post(
        "/api/shows", json=dict(show_body, preset_id=preset.id, preset_hash=preset.fingerprint)
    )
    assert show.status_code == 201, show.text
    path = f"/api/episodes/{production.run_id}"
    created = client.post(
        "/api/episodes/start",
        json=dict(
            run_id=str(production.run_id),
            show_id=show.json()["id"],
            show_revision=1,
            topic="Why did this happen?",
            minutes=30,
            knowledge_cutoff="2026-12-02",
        ),
    )
    assert created.status_code == 202, created.text
    worker = Worker(store, paid=True)
    job = worker.claim()
    with pytest.raises(RunFailure, match=COST_FAILURE) as stopped:
        execute(repo, scope[0], job, paid=True)
    worker.finish(job, "failed", stopped.value.code)

    saved = ProductionJournal(repo, scope[0], production.run_id)
    writing_id = UUID(saved.read()["progress"]["writing_run_id"])
    journal = EvaluationJournal(repo, scope[0])
    row = client.get(path).json()
    stop_id = row["budget_stop"]["stop_id"]
    details = {key: value for key, value in row["budget_stop"].items() if key != "stop_id"}
    assert details == dict(
        stage="draft",
        recorded_microusd=expected_cost(model),
        limit_microusd=850_000,
        stage_limit_microusd=467_500,
    )
    assert row["budget_stop"]["recorded_microusd"] > 0
    planning = [body["metadata"]["podgen_stage"] for body in model.requests]
    assert set(planning) == {
        "plan",
        "plan-review",
        "plan-qualifications",
        "plan-revise",
        "plan-review-revised",
        "plan-qualifications-revised",
    }
    assert len(planning) == 10
    assert not speech.calls

    # Episodes stopped before the web projection was introduced still use their archived refusal.
    current = saved.read()
    assert current["progress"].pop(budget_recovery.SUMMARY)["details"] == details
    saved.transition(current["epoch"], current["progress"], current["phase"], current["status"])
    assert client.get(path).json()["budget_stop"] == row["budget_stop"]

    row = client.post(f"{path}/pause").json()
    request = dict(
        command_id=str(uuid4()),
        operation="continue_budget",
        max_total_usd="3.25",
        budget_stop_id=stop_id,
        expected_revision=row["revision"],
    )
    queued = f"{path}/commands"
    invalid = client.post(queued, json=dict(request, max_total_usd="0.85"))
    assert invalid.status_code == 422 and invalid.json()["code"] == "run_cost_allowance_invalid"
    changed = client.post(queued, json=dict(request, budget_stop_id=str(uuid4())))
    assert changed.status_code == 409 and changed.json()["code"] == "episode_writing_budget_stop_changed"
    ordinary = {
        key: value for key, value in request.items() if key not in ("max_total_usd", "budget_stop_id")
    }
    ordinary["operation"] = "resume"
    assert (
        client.post(queued, json=ordinary).json()["code"] == "episode_writing_budget_authorization_required"
    )
    config.enable_paid_actions = False
    assert client.post(queued, json=request).json()["code"] == "paid_actions_disabled_on_this_installation"
    config.enable_paid_actions = True

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: client.post(queued, json=request), range(2)))
    assert all(response.status_code == 202 for response in responses), [r.text for r in responses]
    assert responses[0].json() == responses[1].json()
    assert [body["metadata"]["podgen_stage"] for body in model.requests] == planning
    assert effective_cost_limit(journal, writing_id) == 850_000

    job = worker.claim()
    finished = execute(repo, scope[0], job, paid=True)
    worker.finish(job, "succeeded")
    assert worker.claim() is None
    assert finished["status"] == "assembled"
    assert finished["progress"]["writing_run_id"] == str(writing_id)
    stages = [body["metadata"]["podgen_stage"] for body in model.requests]
    assert [stage for stage in stages if stage.startswith("plan")] == planning
    attempts = journal.attempts(writing_id, "draft")
    assert [attempt["status"] for attempt in attempts] == ["validation_failed", "completed"]
    assert attempts[1]["parent_invocation_id"] == attempts[0]["invocation_id"]
    assert effective_cost_limit(journal, writing_id) == 3_250_000
    assert client.get(path).json()["budget_stop"] is None
    assert client.post(queued, json=request).json()["status"] == "succeeded"
    assert client.post(queued, json=dict(request, max_total_usd="4")).status_code == 409
