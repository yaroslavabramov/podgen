"""Exercise workspace credit and provider decisions on migrated PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from uuid import uuid4

import pytest
from pydantic import ValidationError

from podgen.domain.canonical import digest
from podgen.domain.errors import Conflict, ContractError
from podgen.episodes.production.progress import initial_checkpoint
from podgen.persistence.database import one, query
from podgen.runtime.evaluation.total_input_recovery import COST_FAILURE
from podgen.web.funding import Funding, FundingDenied, FundingPolicy, episode_purchase, ledger
from podgen.web.profiles import Preset
from tests.episode_production_support import setup_episode

from .funding_support import credit, policy
from .support import sign_in, workspace


@pytest.fixture
def offer(database, repo, producer, monkeypatch):
    store = workspace(database, repo.objects, sign_in(database), funding=Funding(policy()))
    episode = uuid4()
    with database.transaction() as tx:
        query(tx, "INSERT INTO episodes(project_id,episode_id) VALUES(:p,:id)", p=store.project, id=episode)
    config, *_ = setup_episode(store.repo, (store.project, episode), producer, monkeypatch)
    return store, config.model_copy(update=dict(target_seconds=840))


def _purchase(store, config, operation="run", *, preset=None, revision=0, **options):
    payload = dict(expected_revision=revision, **options)
    row = dict(
        run_id=config.run_id,
        configuration=config.model_dump(mode="json"),
        revision=revision,
        progress=initial_checkpoint(config),
    )
    return episode_purchase(
        store,
        uuid4(),
        operation,
        payload,
        row,
        preset=preset,
        request_hash=digest(dict(run=str(config.run_id), operation=operation, payload=payload)),
    )


def _reserve(tx, funding, purchase, quote):
    identity = funding.reserve(tx, purchase, quote["quote_hash"])
    return dict(
        project_id=purchase.project_id,
        initiator_id=purchase.initiator_id,
        grant_revision=purchase.grant_revision,
        run_id=purchase.target_id,
        operation=purchase.operation,
        command_id=purchase.job_id,
        admission_id=identity,
    )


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
    purchase = _purchase(store, config)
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
        _purchase(store, changed, preset=preset)
    changed_price = policy()
    changed_price.tariff.episode_credits_per_minute = 4
    with database.transaction() as tx:
        for updated, target in (
            (Funding(changed_price), purchase),
            (store.funding, replace(purchase, request_hash="different")),
        ):
            with pytest.raises(Conflict, match="funding_quote_changed"):
                _reserve(tx, updated, target, quote)
        assert store.funding.balance(tx, store.project)["held_credits"] == 0


def test_single_winner_for_last_credits_and_transactional_rollback(database, offer):
    store, config = offer
    funding = store.funding
    credit(database, store.project, 28)
    requests = [_purchase(store, config.model_copy(update={"run_id": uuid4()})) for _ in range(2)]
    with database.read_transaction() as tx:
        quotes = [funding.quote(tx, purchase) for purchase in requests]
    with pytest.raises(RuntimeError, match="admission failed"):
        with database.transaction() as tx:
            _reserve(tx, funding, requests[0], quotes[0])
            raise RuntimeError("admission failed")
    barrier = Barrier(2)

    def compete(index):
        try:
            with database.transaction() as tx:
                barrier.wait(timeout=10)
                return _reserve(tx, funding, requests[index], quotes[index])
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


def test_replay_resume_grant_and_refund_use_one_quoted_price(database, offer):
    store, config = offer
    credit(database, store.project, 28)
    initial = _purchase(store, config)
    funding = store.funding
    with database.transaction() as tx:
        first = funding.quote(tx, initial)
        job = _reserve(tx, funding, initial, first)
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
        excessive = _purchase(store, config, "continue_budget", revision=1, max_total_usd="26")
        with pytest.raises(ContractError, match="funding_limit_exceeded"):
            current.quote(tx, excessive)
        extension = _purchase(store, config, "continue_budget", revision=1, max_total_usd="8")
        resume = _purchase(store, config, "resume", revision=2)
        for purchase in (extension, resume):
            quote = current.quote(tx, purchase)
            assert (quote["total_credits"], quote["additional_hold_credits"], quote["available_credits"]) == (
                28,
                0,
                0,
            )
            job = _reserve(tx, current, purchase, quote)
            current.verify(tx, job)
        with pytest.raises(FundingDenied, match="funding_limit_exceeded"):
            Funding(policy(max_writing_total_usd="6")).verify(tx, job)
        result = dict(status="assembled", progress={"assembly_ref": {"record_id": str(uuid4())}})
        current.close(tx, job, "succeeded", result=result)
        current.close(tx, job, "succeeded", result=result)
        wallet = current.balance(tx, store.project)
        assert [r["kind"] for r in wallet["entries"]] == ["capture", "hold", "credit"]
        assert wallet["available_credits"] == wallet["held_credits"] == 0
        charge = wallet["entries"][0]
    refund_id = uuid4()
    params = dict(operator="customer support", reason="Unusable recording", reverses=charge["operation_id"])
    with database.transaction() as tx:
        refund = ledger.adjust(tx, store.project, refund_id, "refund", **params)
        assert ledger.adjust(tx, store.project, refund_id, "refund", **params) == refund
        with pytest.raises(Conflict, match="already_refunded"):
            ledger.adjust(tx, store.project, uuid4(), "refund", **params)
        with pytest.raises(Conflict, match="different_input"):
            ledger.adjust(tx, store.project, refund_id, "refund", **dict(params, reason="Other reason"))
        assert current.balance(tx, store.project)["available_credits"] == 28


def test_fence_keeps_uncertain_spend_across_lease_expiry(database, offer):
    store, config = offer
    credit(database, store.project, 28)
    purchase = _purchase(store, config)
    funding = store.funding
    with database.transaction() as tx:
        job = _reserve(tx, funding, purchase, funding.quote(tx, purchase))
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
