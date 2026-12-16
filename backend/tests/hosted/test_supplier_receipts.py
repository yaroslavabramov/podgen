"""Project real private-journal receipts into the supplier ledger."""

import json
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest

from podgen.domain.dispatch import bind, publishing
from podgen.domain.errors import RunFailure
from podgen.persistence.database import one
from podgen.runtime.evaluation.audio.fidelity.budget import INTENT
from podgen.runtime.evaluation.audio.fidelity.contracts import prefix
from podgen.runtime.evaluation.audio.journal import AudioJournal
from podgen.runtime.evaluation.invocation.gateway import ModelGateway
from podgen.runtime.models.contracts import ProviderFault, WireReply
from podgen.web.funding import FundingDenied, receipts
from tests.support.model_step_publication import priced_reader, run

from .funding_support import credit, offer_for, purchase_for, reserve


def _entry(tx, project):
    return one(tx, "SELECT * FROM web_provider_dispatches WHERE project_id=:p", p=project)


@pytest.mark.parametrize("status,complete,held", [(402, True, 0), (402, False, 28), (408, True, 28)])
def test_recognition_refusal_releases_customer_credit_but_keeps_unpriced_supplier_reserve(
    database, repo, producer, monkeypatch, status, complete, held
):
    store, config = offer_for(database, repo, producer, monkeypatch)
    project, funding = store.project, store.funding
    credit(database, project, 28)
    order = purchase_for(store, config)
    with database.transaction() as tx:
        job = reserve(tx, funding, order, funding.quote(tx, order))

    journal = AudioJournal(store.repo, project, uuid4())
    key = prefix(uuid4())

    def enforce(tx, kind, identity):
        funding.verify(tx, job, kind=kind, identity=identity)

    with bind(lambda *_: None, commit=enforce), publishing("audio_recognition", f"{journal.run_id}:{key}"):
        journal.put(key + ":submit", dict(contract=INTENT, reservation_usd="0.001"))
    journal.put(
        key + ":receipt",
        dict(contract="audio-recognition-http-receipt/1", status_code=status, complete=complete, error=None),
    )
    with database.transaction() as tx:
        funding.close(tx, job, "failed")
        entry = _entry(tx, project)
        assert entry["outcome"] == "unknown" and entry["amount_usd"] is None
        assert entry["reserved_usd"] == Decimal("0.001")
        assert funding.balance(tx, project)["held_credits"] == held


@pytest.mark.parametrize("outcome", ["rejected", "uncertain", "incomplete", "over_limit"])
def test_submit_and_recovery_charge_one_provider_operation(database, repo, producer, monkeypatch, outcome):
    store, config = offer_for(database, repo, producer, monkeypatch)
    funding, project = store.funding, store.project
    credit(database, project, 28)
    if outcome == "over_limit":
        funding.policy.variable_costs["model_submit"] = "0.001"
    order = purchase_for(store, config)
    with database.transaction() as tx:
        job = reserve(tx, funding, order, funding.quote(tx, order))

    journal, command, invocation, profile, body = priced_reader(store.repo, project)
    calls = []

    def response(usage):
        message = dict(
            id="resp_priced",
            status="completed",
            model=body["model"],
            metadata=body["metadata"],
            output=[],
            usage=usage,
        )
        return WireReply(json.dumps(message).encode())

    def submit(request, **kwargs):
        calls.append(request)
        if outcome == "rejected":
            raise ProviderFault(
                "provider_http_429", reply=WireReply(b'{"error":{"code":"credit_balance_exhausted"}}', 429)
            )
        if outcome == "uncertain":
            raise ProviderFault("provider_transport_outcome_unknown", ambiguous=True)
        return response(dict(output_tokens=8))

    def enforce(tx, kind, identity):
        funding.verify(tx, job, kind=kind, identity=identity)

    def observe(kind, identity):
        with database.transaction() as tx:
            enforce(tx, kind, identity)

    provider = SimpleNamespace(count=lambda _: WireReply(b'{"input_tokens":100}'), submit=submit)
    gateway = ModelGateway(journal, lambda _: provider)
    with bind(observe, commit=enforce):
        if outcome == "over_limit":
            with pytest.raises(FundingDenied, match="provider_reservation_not_admitted"):
                run(gateway, invocation, profile, command.limits)
        elif outcome == "incomplete":
            run(gateway, invocation, profile, command.limits)
        else:
            with pytest.raises(RunFailure, match="provider_"):
                run(gateway, invocation, profile, command.limits)

    accounting = journal.execution.current_head(command.run_id)["accounting"]
    assert accounting["count_calls"] == 1
    with database.transaction() as tx:
        funding.close(tx, job, "failed")
        entry = _entry(tx, project)
        held = funding.balance(tx, project)["held_credits"]
        if outcome == "over_limit":
            assert not calls and not accounting.get("generation_calls")
            assert entry is None and held == 0
            return
        assert len(calls) == accounting["generation_calls"] == 1
        assert entry["reserved_usd"] == Decimal("0.002810")
        if outcome == "rejected":
            assert entry["outcome"] == "rejected" and entry["amount_usd"] == held == 0
            return
        assert entry["outcome"] == "unknown" and entry["amount_usd"] is None and held == 28
    if outcome == "incomplete":
        row = journal.invocation(command.run_id, "reader-review")
        gateway._archive_reply(row, response(dict(input_tokens=105, output_tokens=8)), body)
        with database.transaction() as tx:
            for _ in range(2):
                assert not receipts.reconcile(tx, project, order.key).unpriced
                corrected = _entry(tx, project)
                assert corrected["outcome"] == "measured" and corrected["amount_usd"] == Decimal("0.000145")
                assert corrected["evidence_id"] != entry["evidence_id"]
        assert len(calls) == 1


def test_unpriced_completed_research_does_not_hold_failed_customer_delivery(
    database, repo, producer, monkeypatch
):
    from podgen.episodes.production import providers
    from podgen.web.funding import Funding, treasury
    from podgen.web.jobs import Queue
    from podgen.web.worker import Worker
    from tests.episode_production_support import setup_episode
    from tests.research_material_provider import ResearchProvider

    from .funding_support import policy, prepare_episode, submit, verified
    from .queue_support import isolate_queue
    from .support import sign_in, workspace

    class Rejected(ResearchProvider):
        def submit(self, body, **kwargs):
            raise ProviderFault(
                "provider_http_429", reply=WireReply(b'{"error":{"code":"credit_balance_exhausted"}}', 429)
            )

    store = workspace(database, repo.objects, sign_in(database), funding=Funding(policy()))
    config, runner, research, *_ = setup_episode(
        store.repo, (store.project, None), producer, monkeypatch, enable_browser=False
    )
    settings = prepare_episode(store, verified(config, monkeypatch))
    credit(database, store.project, 28)
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture")
    monkeypatch.setattr(providers, "research_provider", lambda _: research)
    monkeypatch.setattr(providers, "model_provider", lambda _: Rejected())
    queue = Queue(database, repo.objects, funding=store.funding, paid=True)
    with isolate_queue(database):
        command, offer = submit(store, settings, runner.journal, "run")
        job = queue.claim()
        result = Worker(queue).execute(job)
        assert result["status"] == "failed"
    with database.transaction() as tx:
        order = treasury.usage(tx, store.project, command.command_id)
        actions = {r["action"]: r for r in order["dispatches"]}
        research = actions["hosted_research_submit"]
        assert research["outcome"] == "unknown" and research["reserved_usd"] > 0
        assert actions["model_submit"]["outcome"] == "rejected"
        assert treasury.reconcile(tx, store.project, job["admission_id"]) == dict(
            state="released", unresolved_supplier_costs=True
        )
        assert store.funding.balance(tx, store.project)["available_credits"] == offer["total_credits"]
