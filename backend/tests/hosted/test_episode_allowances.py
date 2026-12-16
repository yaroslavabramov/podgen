"""The browser chooses duration and approves credits. Supplier ceilings stay server-side."""

from dataclasses import replace
from uuid import UUID, uuid4

import pytest

from podgen.domain import cost_budget
from podgen.domain.canonical import digest
from podgen.episodes.production import providers
from podgen.episodes.production.budget_recovery import SUMMARY
from podgen.episodes.production.journal import ProductionJournal
from podgen.persistence.database import one
from podgen.runtime.evaluation.total_input_recovery import COST_FAILURE
from podgen.web.command_admission import Admission
from podgen.web.context import SESSION_COOKIE
from podgen.web.contracts import CommandInput
from podgen.web.jobs import Queue
from podgen.web.profiles import LongEpisodeLimits
from podgen.web.worker import Worker
from tests.episode_production_support import REPORT, ScriptRecognizer, Speech
from tests.hosted_research_support import Provider, response
from tests.research_material_provider import ResearchProvider

from .browser import client, create_show, episode_body, login, prefix
from .funding_support import credit
from .queue_support import isolate_queue
from .support import workspace


@pytest.fixture
def operator(operator):
    return replace(
        operator,
        long_episode_limits=LongEpisodeLimits(min_minutes=60, max_research_jobs=5, writing_max_cost_usd="8"),
    )


def test_hosted_duration_selects_effective_limits_and_binds_the_offer(platform, issuer, database):
    policy = platform.state.funding.policy
    policy.limits.max_minutes = 70
    policy.limits.max_research_jobs = 4
    with client(platform) as browser:
        session = login(browser, issuer)
        project = UUID(session["workspaces"][0]["project_id"])
        root = prefix(session)
        credit(database, project, 120)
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
            assert browser.post(start + "/quote", json=dict(order, **invalid)).status_code == 422
        offer = browser.post(start + "/quote", json=order).json()
        assert offer["total_credits"] == 120 and "_usd" not in str(offer)
        headers = {"X-Podgen-Quote": offer["quote_hash"]}
        policy.limits.max_research_jobs = 3
        assert browser.post(start, json=order, headers=headers).status_code == 409
        assert browser.get(root + "/funding").json()["held_credits"] == 0
        assert browser.get(root + "/episodes").json()["items"] == []
        policy.limits.max_research_jobs = 4
        assert browser.post(start, json=order, headers=headers).status_code == 202
        policy.limits.max_research_jobs = 3
        assert browser.post(start + "/quote", json=order).json() == offer
        assert browser.post(start, json=order, headers=headers).status_code == 202
        with database.read_transaction() as tx:
            saved = one(
                tx, "SELECT configuration FROM episode_production_runs WHERE project_id=:p", p=project
            )["configuration"]["settings"]
        assert saved["writing_max_cost_usd"] == "8" and saved["max_research_jobs"] == 4


def _legacy_continuation(store, journal, command):
    """Admit the previous browser contract through the real queue and credit transaction."""
    body = CommandInput(**command, max_total_usd="2")
    payload = body.model_dump(mode="json", exclude={"command_id", "operation"}, exclude_none=True)
    fingerprint = digest(dict(target=str(journal.run_id), command=body.model_dump(mode="json")))

    def order(**options):
        admission = Admission(
            fingerprint,
            lambda tx: (journal.read(tx=tx, lock=True), None, payload),
            lambda *a, **kw: True,
            **options,
        )
        return store.enqueue(body.command_id, journal.run_id, body.operation, payload, admission=admission)

    quote = order(quote_only=True)
    order(quote_hash=quote["quote_hash"])
    return body.model_dump(mode="json"), quote


@pytest.mark.parametrize("allowed", [False, True])
def test_credit_only_retry_preserves_authorized_work(platform, issuer, database, repo, monkeypatch, allowed):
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
    queue = Queue(database, repo.objects, funding=platform.state.funding, paid=True)
    limits = queue.funding.policy.limits
    limits.max_writing_total_usd = "3.250000999" if allowed else "0.851"
    with isolate_queue(database), client(platform) as browser:
        session = login(browser, issuer)
        project = UUID(session["workspaces"][0]["project_id"])
        root = prefix(session)
        credit(database, project, 30)
        order = episode_body(create_show(browser, root))
        start = root + "/episodes/start"
        offer = browser.post(start + "/quote", json=order).json()
        assert (
            browser.post(start, json=order, headers={"X-Podgen-Quote": offer["quote_hash"]}).status_code
            == 202
        )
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
        assert browser.get(root + "/funding").json()["held_credits"] == (30 if allowed else 0)
        planned = [request["metadata"]["podgen_stage"] for request in model.requests]
        command = dict(
            command_id=str(uuid4()),
            operation="continue_budget",
            expected_revision=detail["revision"],
            budget_stop_id=stop["stop_id"],
        )
        url = base + "/commands"
        assert browser.post(url + "/quote", json=dict(command, max_total_usd="2")).status_code == 422
        assert (
            browser.post(url + "/quote", json=dict(command, budget_stop_id=str(uuid4()))).status_code == 409
        )
        quote = browser.post(url + "/quote", json=command)
        if not allowed:
            assert quote.status_code == 422 and quote.json()["code"] == "episode_continuation_unavailable"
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
            assert browser.post(url + "/quote", json=command).json()["additional_hold_credits"] == 30
            store = workspace(
                database, repo.objects, browser.cookies[SESSION_COOKIE], project, funding=queue.funding
            )
            legacy, original = _legacy_continuation(store, journal, command)
            monkeypatch.setattr(repo.objects, "read", lambda *a: pytest.fail("archive read on replay"))
            assert browser.post(url + "/quote", json=legacy).json() == original
            headers = {"X-Podgen-Quote": original["quote_hash"]}
            assert browser.post(url, json=legacy, headers=headers).status_code == 202
            assert browser.post(url, json=command, headers=headers).status_code == 409
            assert queue.claim()["payload"]["max_total_usd"] == "2"
            return
        assert quote.status_code == 200, quote.text
        assert quote.json()["total_credits"] == 30 and quote.json()["additional_hold_credits"] == 0
        headers = {"X-Podgen-Quote": quote.json()["quote_hash"]}
        limits.max_writing_total_usd = "4"
        assert browser.post(url, json=command, headers=headers).status_code == 409
        limits.max_writing_total_usd = "3.250000999"
        assert browser.post(url, json=command, headers=headers).status_code == 202
        limits.max_writing_total_usd = "4"
        assert browser.post(url + "/quote", json=command).json() == quote.json()
        assert browser.post(url, json=command, headers=headers).status_code == 202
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
        assert browser.post(url, json=command, headers=headers).json()["status"] == "succeeded"
        assert [r["kind"] for r in browser.get(root + "/funding").json()["entries"]] == [
            "capture",
            "hold",
            "credit",
        ]
