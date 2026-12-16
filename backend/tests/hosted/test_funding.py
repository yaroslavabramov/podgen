"""Exercise workspace credit and provider decisions on migrated PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from uuid import uuid4

import pytest
from pydantic import ValidationError

from podgen.domain.errors import Conflict, ContractError
from podgen.persistence.database import one
from podgen.runtime.evaluation.total_input_recovery import COST_FAILURE
from podgen.web.funding import Funding, FundingDenied, FundingPolicy, ledger
from podgen.web.profiles import Preset

from .funding_support import credit, offer_for, policy, purchase_for, reserve


@pytest.fixture
def offer(database, repo, producer, monkeypatch):
    return offer_for(database, repo, producer, monkeypatch)


def test_credits_require_explicit_positive_integer_tariffs():
    with pytest.raises(ValidationError):
        FundingPolicy.model_validate({})
    valid = policy().model_dump()
    for invalid in (False, 0, -1, 2.5, "5"):
        valid["tariff"]["preview_credits"] = invalid
        with pytest.raises(ValidationError):
            FundingPolicy.model_validate(valid)
    assert not Funding(None).enabled


def test_server_caps_and_changed_offer_before_admission(database, offer):
    store, config = offer
    purchase = purchase_for(store, config)
    credit(database, store.project, 100)
    with database.read_transaction() as tx:
        quote = store.funding.quote(tx, purchase)
        assert quote["total_credits"] == 28 and quote["additional_hold_credits"] == 28
        for limits in (
            dict(max_minutes=10),
            dict(max_audio_usd="4"),
            dict(max_writing_total_usd="4"),
            dict(max_research_jobs=1),
        ):
            with pytest.raises(ContractError, match="funding_limit_exceeded"):
                Funding(policy(**limits)).quote(tx, purchase)
        with pytest.raises(ContractError, match="hosted_funding_disabled"):
            Funding(None).quote(tx, purchase)
        no_variable = policy()
        no_variable.variable_costs.clear()
        with pytest.raises(ContractError, match="provider_risk_not_authorized"):
            Funding(no_variable).quote(tx, purchase)
    preset = Preset("test", "test", config)
    changed = config.model_copy(
        update=dict(settings=config.settings.model_copy(update=dict(writing_max_cost_usd="6")))
    )
    with pytest.raises(ContractError, match="episode_budget_unavailable"):
        purchase_for(store, changed, preset=preset)
    changed_price = policy()
    changed_price.tariff.episode_credits_per_minute = 4
    with database.transaction() as tx:
        for updated, target in (
            (Funding(changed_price), purchase),
            (store.funding, replace(purchase, request_hash="different")),
        ):
            with pytest.raises(Conflict, match="funding_quote_changed"):
                reserve(tx, updated, target, quote)
        assert store.funding.balance(tx, store.project)["held_credits"] == 0


def test_single_winner_for_last_credits_and_transactional_rollback(database, offer):
    store, config = offer
    funding = store.funding
    credit(database, store.project, 28)
    requests = [purchase_for(store, config.model_copy(update={"run_id": uuid4()})) for _ in range(2)]
    with database.read_transaction() as tx:
        quotes = [funding.quote(tx, purchase) for purchase in requests]
    with pytest.raises(RuntimeError, match="admission failed"):
        with database.transaction() as tx:
            reserve(tx, funding, requests[0], quotes[0])
            raise RuntimeError("admission failed")
    barrier = Barrier(2)

    def compete(index):
        try:
            with database.transaction() as tx:
                barrier.wait(timeout=10)
                return reserve(tx, funding, requests[index], quotes[index])
        except Conflict as exc:
            assert exc.code == "insufficient_available_credits"

    with ThreadPoolExecutor(2) as threads:
        winners = [job for job in threads.map(compete, range(2)) if job]
    assert len(winners) == 1
    with database.transaction() as tx:
        assert funding.balance(tx, store.project)["available_credits"] == 0
        with pytest.raises(Conflict, match="insufficient_available_credits"):
            ledger.adjust(
                tx,
                store.project,
                uuid4(),
                "debit",
                credits=1,
                operator="ops",
                reason="Would violate the hold",
            )
        funding.close(tx, winners[0], "cancelled")
        funding.close(tx, winners[0], "cancelled")
        wallet = funding.balance(tx, store.project)
        assert wallet["available_credits"] == 28
        assert [r["kind"] for r in wallet["entries"]] == ["release", "hold", "credit"]


def test_unverified_legacy_profile_cannot_create_a_new_purchase(database, offer):
    store, config = offer
    old = config.model_copy(
        update=dict(settings=config.settings.model_copy(update=dict(audio_verification=None)))
    )
    credit(database, store.project, 28)
    with pytest.raises(ContractError, match="hosted_audio_verification_required"):
        purchase_for(store, old, preset=Preset("old", "old", old))
    purchase = purchase_for(store, old, "resume")
    with database.transaction() as tx:
        with pytest.raises(ContractError, match="hosted_audio_verification_required"):
            store.funding.quote(tx, purchase)
        with pytest.raises(ContractError, match="hosted_audio_verification_required"):
            store.funding.reserve(tx, purchase, "0" * 64)
        assert store.funding.balance(tx, store.project)["held_credits"] == 0


def test_replay_resume_and_grant_use_one_quote_and_wait_for_publication(database, offer):
    store, config = offer
    credit(database, store.project, 28)
    initial = purchase_for(store, config)
    funding = store.funding
    with database.transaction() as tx:
        first = funding.quote(tx, initial)
        job = reserve(tx, funding, initial, first)
        funding.close(tx, job, "failed", code=COST_FAILURE)
    expensive = policy()
    expensive.tariff.episode_credits_per_minute = 4
    current = Funding(expensive)
    with database.transaction() as tx:
        replay = dict(
            initiator_id=store.initiator_id,
            grant_revision=store.grant_revision,
            request_hash=initial.request_hash,
            quote_hash=first["quote_hash"],
        )
        assert current.replay(tx, job, **replay) == first
        for key, value in (
            ("initiator_id", uuid4()),
            ("grant_revision", 5),
            ("request_hash", "other"),
            ("quote_hash", "other"),
        ):
            with pytest.raises(Conflict, match="funding_admission_changed"):
                current.replay(tx, job, **dict(replay, **{key: value}))
        excessive = purchase_for(store, config, "continue_budget", revision=1, max_total_usd="26")
        with pytest.raises(ContractError, match="funding_limit_exceeded"):
            current.quote(tx, excessive)
        extension = purchase_for(store, config, "continue_budget", revision=1, max_total_usd="8")
        resume = purchase_for(store, config, "resume", revision=2)
        for purchase in (extension, resume):
            quote = current.quote(tx, purchase)
            assert (quote["total_credits"], quote["additional_hold_credits"], quote["available_credits"]) == (
                28,
                0,
                0,
            )
            job = reserve(tx, current, purchase, quote)
            current.verify(tx, job)
        with pytest.raises(FundingDenied, match="funding_limit_exceeded"):
            Funding(policy(max_writing_total_usd="6")).verify(tx, job)
        result = dict(status="assembled", progress={"assembly_ref": {"record_id": str(uuid4())}})
        current.close(tx, job, "succeeded", result=result)
        current.close(tx, job, "succeeded", result=result)
        wallet = current.balance(tx, store.project)
        assert [r["kind"] for r in wallet["entries"]] == ["hold", "credit"]
        assert wallet["available_credits"] == 0 and wallet["held_credits"] == 28


def test_fence_keeps_uncertain_spend_across_lease_expiry(database, offer):
    store, config = offer
    credit(database, store.project, 28)
    purchase = purchase_for(store, config)
    funding = store.funding
    with database.transaction() as tx:
        job = reserve(tx, funding, purchase, funding.quote(tx, purchase))
        for kind in ("model_count", "research_count", "hosted_research_get"):
            funding.verify(tx, job, kind=kind, identity="observed")
        with pytest.raises(FundingDenied, match="unknown_external_action"):
            funding.verify(tx, job, kind="new_paid_action", identity="unsupported")
        with pytest.raises(FundingDenied, match="funding_admission_missing"):
            funding.verify(tx, dict(job, initiator_id=uuid4()))
        with pytest.raises(FundingDenied, match="hosted_funding_disabled"):
            Funding(None).verify(tx, job)
        identity = str(uuid4())
        funding.verify(tx, job, kind="hosted_research_submit", identity=identity)
        with pytest.raises(FundingDenied, match="provider_reservation_not_admitted"):
            funding.verify(tx, job, kind="hosted_research_submit", identity=identity)
        funding.close(tx, job, "interrupted")
        funding.close(tx, job, "failed")
        assert funding.balance(tx, store.project)["held_credits"] == 28
        failed = one(tx, "SELECT * FROM web_provider_dispatches WHERE project_id=:p", p=store.project)
        assert failed["outcome"] == "unknown" and failed["amount_usd"] is None and failed["reserved_usd"] == 1


def test_global_pause_stops_intents_but_allows_polling_and_settlement(database, offer):
    from podgen.persistence.database import query

    store, config = offer
    funding = store.funding
    credit(database, store.project, 28)
    episode = purchase_for(store, config)
    with database.engine.connect() as tx:
        # Roll back the test purchase and the global switch together.
        job = reserve(tx, funding, episode, funding.quote(tx, episode))
        query(tx, "UPDATE web_spend_control SET enabled=false WHERE singleton")
        with pytest.raises(FundingDenied, match="new_spending_paused"):
            funding.verify(tx, job, kind="hosted_research_submit", identity=str(uuid4()))
        funding.verify(tx, job, kind="hosted_research_get", identity=str(uuid4()))
        funding.close(tx, job, "cancelled")
        assert funding.balance(tx, store.project)["available_credits"] == 28
