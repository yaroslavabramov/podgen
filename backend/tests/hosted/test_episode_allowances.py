"""The browser chooses duration. Supplier ceilings stay server-side."""

from dataclasses import replace
from uuid import UUID, uuid4

import pytest

from podgen.domain import cost_budget
from podgen.episodes.production import providers
from podgen.episodes.production.budget_recovery import SUMMARY
from podgen.episodes.production.journal import ProductionJournal
from podgen.persistence.database import one
from podgen.runtime.evaluation.total_input_recovery import COST_FAILURE
from podgen.web.profiles import LongEpisodeLimits
from podgen.web.worker import Worker
from tests.episode_production_support import REPORT, ScriptRecognizer, Speech
from tests.hosted_research_support import Provider, response
from tests.research_material_provider import ResearchProvider
from tests.support.delivery import DeliveryDriver

from .browser import client, create_show, episode_body, login, prefix
from .queue_support import isolate_queue


@pytest.fixture
def operator(operator):
    return replace(
        operator,
        long_episode_limits=LongEpisodeLimits(min_minutes=60, max_research_jobs=5, writing_max_cost_usd="8"),
    )


def test_hosted_duration_selects_effective_limits_and_binds_the_offer(platform, issuer, database):
    policy = platform.state.config.limits
    policy.max_minutes = 70
    policy.max_research_jobs = 4
    with client(platform) as browser:
        session = login(browser, issuer)
        project = UUID(session["workspaces"][0]["project_id"])
        root = prefix(session)
        settings = browser.get(root + "/session")
        assert "_usd" not in settings.text and "_usd" not in browser.get("/openapi.json").text
        preset = settings.json()["presets"][0]
        assert (preset["min_minutes"], preset["max_minutes"], preset["max_research_jobs"]) == (3, 70, 2)
        assert preset["long_episode_limits"] == dict(min_minutes=60, max_research_jobs=4)
        show = create_show(browser, root)
        order = episode_body(show, minutes=60)
        start = root + "/episodes/start"
        for invalid in (
            dict(minutes=71),
            dict(max_research_jobs=5),
            dict(minutes=59, max_research_jobs=3),
            dict(writing_max_cost_usd="1"),
        ):
            assert browser.post(start, json=dict(order, **invalid)).status_code == 422
        policy.max_research_jobs = 4
        assert browser.post(start, json=order).status_code == 202
        policy.max_research_jobs = 3
        assert browser.post(start, json=order).status_code == 202
        with database.read_transaction() as tx:
            saved = one(
                tx, "SELECT configuration FROM episode_production_runs WHERE project_id=:p", p=project
            )["configuration"]["settings"]
        assert saved["writing_max_cost_usd"] == "8" and saved["max_research_jobs"] == 4


@pytest.mark.parametrize("allowed", [False, True])
def test_budget_retry_preserves_authorized_work(platform, issuer, database, repo, monkeypatch, allowed):
    monkeypatch.setattr(cost_budget, "LIMIT_USD", "0.85")
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture")
    research = Provider(
        response("completed", steps=[dict(type="model_output", content=[dict(type="text", text=REPORT)])])
    )
    model = ResearchProvider()
    monkeypatch.setattr(providers, "research_provider", lambda _: research)
    monkeypatch.setattr(providers, "model_provider", lambda _: model)
    monkeypatch.setattr(providers, "audio_transport", Speech)
    queue = DeliveryDriver(database, repo.objects, limits=platform.state.config.limits, paid=True)
    limits = queue.limits
    limits.max_writing_total_usd = "3.250000999" if allowed else "0.851"
    with isolate_queue(database), client(platform) as browser:
        session = login(browser, issuer)
        project = UUID(session["workspaces"][0]["project_id"])
        root = prefix(session)
        order = episode_body(create_show(browser, root))
        start = root + "/episodes/start"
        assert browser.post(start, json=order).status_code == 202
        job = queue.claim()
        native = queue.repository(job)
        journal = ProductionJournal(native, project, job["run_id"])
        recognizer = ScriptRecognizer(native, project, job["run_id"])
        monkeypatch.setattr(providers, "recognition_transport", lambda _: recognizer)
        worker = Worker(queue)
        result = worker.execute(job)
        assert result["error_code"] == COST_FAILURE
        base = root + "/episodes/" + order["run_id"]
        detail = browser.get(base).json()
        stop = detail["budget_stop"]
        assert stop == dict(stage="draft", stop_id=stop["stop_id"], can_continue=allowed)
        planned = [request["metadata"]["podgen_stage"] for request in model.requests]
        command = dict(
            command_id=str(uuid4()),
            operation="continue_budget",
            expected_revision=detail["revision"],
            budget_stop_id=stop["stop_id"],
        )
        url = base + "/commands"
        assert browser.post(url, json=dict(command, max_total_usd="2")).status_code == 422
        assert browser.post(url, json=dict(command, budget_stop_id=str(uuid4()))).status_code == 409
        result = browser.post(url, json=command)
        if not allowed:
            assert result.status_code == 422 and result.json()["code"] == "episode_continuation_unavailable"
            assert queue.claim() is None and len(research.calls) == 1 and len(model.requests) == len(planned)
            limits.max_writing_total_usd = "3"
            # Historical failures lack the internal price projection. Derive it
            # from the archived request without rewriting a published revision.
            current = journal.read()
            del current["progress"][SUMMARY]["retry_cost"]
            journal.transition(current["epoch"], current["progress"], current["phase"], current["status"])
            detail = browser.get(base).json()
            assert detail["budget_stop"]["can_continue"]
            assert "retry_cost" not in journal.read()["progress"][SUMMARY]
            command["expected_revision"] = detail["revision"]
            assert browser.post(url, json=command).status_code == 202
            monkeypatch.setattr(repo.objects, "read", lambda *a: pytest.fail("archive read on replay"))
            assert browser.post(url, json=command).status_code == 202
            assert queue.claim()["payload"]["max_total_usd"] == "3"
            return
        assert result.status_code == 202, result.text
        limits.max_writing_total_usd = "4"
        assert browser.post(url, json=command).status_code == 202
        retry = queue.claim()
        assert retry["payload"]["max_total_usd"] == "3.25"
        previous = journal.read()["progress"]
        assert previous[SUMMARY]["retry_cost"]["minimum_total_microusd"] > 851000
        finished = worker.execute(retry)
        assert finished["status"] == "succeeded", finished["error_code"]
        saved = journal.read()
        assert (
            saved["status"] == "assembled"
            and saved["progress"]["writing_run_id"] == previous["writing_run_id"]
        )
        assert len(research.calls) == 1 and queue.claim() is None
        assert [
            b["metadata"]["podgen_stage"]
            for b in model.requests
            if b["metadata"]["podgen_stage"].startswith("plan")
        ] == planned
        assert browser.post(url, json=command).json()["status"] == "succeeded"
