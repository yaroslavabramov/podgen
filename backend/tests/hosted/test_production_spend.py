"""Trace both credit and supplier accounting through the real offline coordinator."""

from uuid import UUID, uuid4, uuid5

import pytest

from podgen.domain.errors import Conflict
from podgen.episodes.production import providers, review
from podgen.episodes.production.contracts import AudioVerification
from podgen.persistence.database import query
from podgen.runtime.evaluation.audio.fidelity.processing import revisions
from podgen.runtime.evaluation.audio.local_replacement.contracts import prefix
from podgen.web.funding import Funding, ledger, treasury
from podgen.web.jobs import COMMANDS, Queue
from podgen.web.worker import Worker
from tests.episode_production_support import setup_episode
from tests.support.episode_audio import LongScriptProvider, Recognizer
from tests.support.web_worker import expire, saved

from .funding_support import credit, policy, prepare_episode, submit
from .queue_support import isolate_queue
from .support import sign_in, workspace


def test_offline_production_and_local_repair_charge_their_own_receipts(database, repo, producer, monkeypatch):
    store = workspace(database, repo.objects, sign_in(database), funding=Funding(policy()))
    repo, project = store.repo, store.project
    credit(database, project, 100)
    config, runner, hosted, _, speech, _ = setup_episode(
        repo, (project, None), producer, monkeypatch, enable_browser=False
    )
    verification = AudioVerification(
        price=dict(
            usd_per_audio_minute="0.006", source_url="https://example.com/fixture", checked_at="2026-12-01"
        )
    )
    settings = config.settings.model_copy(
        update=dict(audio_verification=verification, audio_max_part_characters=256)
    )
    config = config.model_copy(update=dict(target_seconds=840, settings=settings))
    models = LongScriptProvider()
    monkeypatch.setenv("FISH_API_KEY", "fixture")
    recognizer = Recognizer(repo, project, runner, config.run_id, misheard=True)
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture")
    monkeypatch.setattr(providers, "research_provider", lambda _: hosted)
    monkeypatch.setattr(providers, "model_provider", lambda _: models)
    monkeypatch.setattr(providers, "audio_transport", lambda: speech)
    monkeypatch.setattr(providers, "recognition_transport", lambda _: recognizer)
    workspace_settings = prepare_episode(store, config)
    queue = Queue(database, repo.objects, funding=store.funding, paid=True)
    worker = Worker(queue)

    def execute(operation, **fields):
        with isolate_queue(database):
            body, offer = submit(store, workspace_settings, runner.journal, operation, **fields)
            job = queue.claim()
            assert job["command_id"] == body.command_id
            if operation == "repair":

                def lose_process(job, status, code, result):
                    assert status == "succeeded" and code is None
                    raise InterruptedError("crashed after publishing the repaired master")

                with monkeypatch.context() as stop:
                    stop.setattr(queue, "finish", lose_process)
                    with pytest.raises(InterruptedError, match="crashed after publishing"):
                        worker.execute(job)
                expire(queue, job)
                queue.next_delay({COMMANDS})
            else:
                worker.execute(job)
            final = saved(queue, job)
            assert final["status"] == ("interrupted" if operation == "repair" else "succeeded"), final[
                "error_code"
            ]
        return runner.journal.read(), offer, job

    row, first, _ = execute("run")
    assert first["total_credits"] == 28
    assert row["status"] == "assembled" and len(hosted.calls) == 1
    with database.read_transaction() as tx:
        assert store.funding.balance(tx, project)["available_credits"] == 72
    _, audio, verified, _ = review.context(repo, project, row)
    audit = UUID(verified["final_audit_id"])
    report = revisions(audio, audit)[-1]["result"]["report"]
    target = next(item for item in report["candidates"] if item["review_route"] == "user_confirmation")
    candidate = UUID(target["candidate_id"])
    proposal = uuid5(config.run_id, f"episode-repair:{audit}:{candidate}")
    recognizer.spliced = lambda: audio.get(prefix(proposal) + ":proposal")["payload"]
    delivered, second, repair = execute("repair", candidate_ids=[candidate])
    assert second["total_credits"] == 5
    assert delivered["progress"]["audio_master"]["kind"] == "local_master"
    with database.read_transaction() as tx:
        wallet = store.funding.balance(tx, project)
        assert wallet["held_credits"] == 0 and wallet["available_credits"] == 67
        uses = list(
            query(
                tx,
                """
            SELECT action,outcome,count(*) n,sum(amount_usd) cost FROM web_provider_dispatches
            WHERE project_id=:p GROUP BY action,outcome""",
                p=project,
            ).mappings()
        )
    costs = {(r["action"], r["outcome"]): r["cost"] for r in uses}
    assert costs["hosted_research_submit", "unknown"] is None
    assert costs["exa_contents", "measured"] == 0
    for kind in ("audio_submit", "audio_recognition", "audio_replacement", "audio_localization"):
        assert costs[kind, "estimated"] > 0
    model = [r for r in uses if r["action"] == "model_submit"]
    assert len(model) == 1 and model[0]["n"] == len(models.requests)
    assert costs["model_submit", "measured"] > 0
    with database.transaction() as tx:
        assert treasury.reconcile(tx, project, repair["admission_id"]) == dict(
            state="captured", unresolved_supplier_costs=False
        )
        cost = treasury.usage(tx, project, repair["command_id"])
        assert cost["state"] == "captured" and cost["current_admission"] == repair["admission_id"]
        assert {x["action"] for x in cost["dispatches"]} == {"audio_replacement", "audio_localization"}
        charge = wallet["entries"][0]
        assert charge["kind"] == "capture" and charge["balance_delta"] == -5
        params = dict(operator="support", reason="Unusable repair", reverses=charge["operation_id"])
        operation = uuid4()
        refund = ledger.adjust(tx, project, operation, "refund", **params)
        assert ledger.adjust(tx, project, operation, "refund", **params) == refund
        with pytest.raises(Conflict, match="already_refunded"):
            ledger.adjust(tx, project, uuid4(), "refund", **params)
        with pytest.raises(Conflict, match="different_input"):
            ledger.adjust(tx, project, operation, "refund", **dict(params, reason="Other"))
        assert refund["balance_delta"] == 5
        assert store.funding.balance(tx, project)["available_credits"] == 72
