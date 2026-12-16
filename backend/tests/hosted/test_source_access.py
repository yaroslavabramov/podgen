"""Hosted source policy from operator export through an in-flight worker request."""

from uuid import uuid4

import httpx
import pytest

from podgen.domain.acquisition import VERSION, AcquisitionRequest
from podgen.domain.dispatch import bind
from podgen.domain.errors import ContractError
from podgen.episodes.production import providers
from podgen.episodes.production.journal import ProductionJournal
from podgen.persistence.database import one
from podgen.research.exa import pages
from podgen.sources.acquisition import network, service
from podgen.sources.acquisition.http import HttpSourceFetcher
from podgen.sources.acquisition.profile import load_profile, parse_profile
from podgen.web import commands
from podgen.web.funding import Funding, purchases
from podgen.web.identity import memberships
from podgen.web.jobs import Queue
from podgen.web.worker import Worker
from tests.episode_production_support import REPORT, setup_episode
from tests.hosted_research_support import Provider, response
from tests.support.web_worker import saved

from .funding_support import credit, offer_for, policy, prepare_episode, purchase_for, submit, verified
from .queue_support import isolate_queue
from .support import sign_in, workspace


def test_operator_export_disables_browser_only_on_the_hosted_copy(repo, scope, operator, bundle):
    ref = operator.config.settings.acquisition.profile_ref
    assert load_profile(repo, scope[0], ref).enable_browser
    [profile] = [item for item in bundle.profiles if item.payload.get("implementation") == VERSION]
    assert profile.payload["configuration"]["enable_browser"] is False
    assert bundle.check().presets[0].configuration["settings"]["acquisition"]["profile_ref"] == {
        "$artifact": profile.key
    }
    # Old profiles can also omit the switch, which enables Chromium by default.
    del profile.payload["configuration"]["enable_browser"]
    with pytest.raises(ContractError, match="hosted_browser_acquisition_forbidden"):
        bundle.check()


@pytest.mark.asyncio
async def test_old_browser_profile_cannot_be_sold_or_started(database, repo, producer, monkeypatch):
    store = workspace(database, repo.objects, sign_in(database), funding=Funding(policy()))
    config, *_ = setup_episode(store.repo, (store.project, None), producer, monkeypatch)
    purchase = purchase_for(store, verified(config, monkeypatch).model_copy(update=dict(target_seconds=840)))
    credit(database, store.project, 100)
    with database.transaction() as tx:
        with pytest.raises(ContractError, match="hosted_browser_acquisition_forbidden"):
            store.funding.quote(tx, purchase)
        with pytest.raises(ContractError, match="hosted_browser_acquisition_forbidden"):
            store.funding.reserve(tx, purchase, "0" * 64)
        assert store.funding.balance(tx, store.project)["held_credits"] == 0
    request = AcquisitionRequest(
        operation_id=uuid4(),
        source_id=uuid4(),
        url="https://example.org/story",
        profile_ref=config.settings.acquisition.profile_ref,
        rights=config.settings.acquisition.rights,
    )
    with bind(lambda *_: pytest.fail("Unsafe acquisition started"), hosted=True):
        with pytest.raises(ContractError, match="hosted_browser_acquisition_forbidden"):
            await service.acquire_source(store.repo, store.project, request)


@pytest.mark.parametrize(
    "missing",
    [
        "TEST_RESEARCH_KEY",
        "EXA_API_KEY",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "TEST_SYNTHESIS_KEY",
        "FISH_API_KEY",
    ],
)
def test_new_order_requires_all_delivery_credentials_before_initial_research(
    database, repo, producer, monkeypatch, missing
):
    store, config = offer_for(database, repo, producer, monkeypatch)
    offers = prepare_episode(store, config)
    journal = ProductionJournal(store.repo, store.project, config.run_id)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture")
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.delenv(missing)
    credit(database, store.project, 100)
    queue = Queue(database, repo.objects, funding=store.funding, paid=True)
    monkeypatch.setattr(providers, "research_provider", lambda _: pytest.fail("Research must not start"))
    with isolate_queue(database):
        submit(store, offers, journal, "run")
        job = queue.claim()
        Worker(queue).execute(job)
        assert saved(queue, job)["error_code"] == "episode_provider_credential_missing"
    with database.read_transaction() as tx:
        assert store.funding.balance(tx, store.project)["available_credits"] == 100
        assert not one(tx, "SELECT 1 FROM web_provider_dispatches WHERE project_id=:p", p=store.project)


@pytest.mark.parametrize("operation", ["run", "resume"])
def test_previously_queued_browser_profile_stops_before_spending(
    database, repo, producer, monkeypatch, operation
):
    store = workspace(database, repo.objects, sign_in(database), funding=Funding(policy()))
    config, production, *_ = setup_episode(store.repo, (store.project, None), producer, monkeypatch)
    config = verified(config, monkeypatch).model_copy(update=dict(target_seconds=840))
    credit(database, store.project, 100)
    offers = prepare_episode(store, config)
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture")
    providers.credentials(store.repo, store.project, config.settings)  # Local execution is still valid.
    monkeypatch.setattr(providers, "research_provider", lambda _: pytest.fail("Research must not start"))
    if operation == "resume":
        commands.pause(store, config.run_id)
    queue = Queue(database, repo.objects, funding=store.funding, paid=True)
    with isolate_queue(database):
        # Reproduce a sale made before hosted profiles excluded the browser.
        with monkeypatch.context() as previous:
            previous.setattr(purchases, "parse_profile", lambda data, **_: parse_profile(data, hosted=False))
            submit(store, offers, production.journal, operation)
        job = queue.claim()
        Worker(queue).execute(job)
        after = saved(queue, job)
    assert after["status"] == "failed" and after["error_code"] == "hosted_browser_acquisition_forbidden"
    with database.read_transaction() as tx:
        assert not one(tx, "SELECT 1 FROM web_provider_dispatches WHERE project_id=:p", p=store.project)
        assert store.funding.balance(tx, store.project)["held_credits"] == 0


def test_worker_revocation_blocks_redirect_before_dns(database, repo, producer, monkeypatch):
    store, config = offer_for(database, repo, producer, monkeypatch)
    credit(database, store.project, 100)
    offers = prepare_episode(store, config)
    journal = ProductionJournal(store.repo, store.project, config.run_id)
    report = response(
        "completed", steps=[dict(type="model_output", content=[dict(type="text", text=REPORT)])]
    )
    provider = Provider(report)
    lookups, requests = [], []

    def resolve(host):
        lookups.append(host)
        return [(None, None, None, None, ("93.184.216.34", 0))]

    def redirect(request):
        requests.append(str(request.url))
        memberships.suspend(database, store.initiator_id, suspended=True, operator="test", reason="revoke")
        return httpx.Response(302, headers={"location": "https://other.example.org/story"})

    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture")
    monkeypatch.setattr(providers, "research_provider", lambda _: provider)
    monkeypatch.setattr(providers, "model_provider", lambda _: pytest.fail("Writing must not start"))
    monkeypatch.setattr(pages, "_check_ssrf", network._check_ssrf)
    monkeypatch.setattr(network, "_resolve_host_infos", resolve)
    monkeypatch.setattr(
        service,
        "HttpSourceFetcher",
        lambda **kwargs: HttpSourceFetcher(transport=httpx.MockTransport(redirect), **kwargs),
    )
    queue = Queue(database, repo.objects, funding=store.funding, paid=True)
    with isolate_queue(database):
        submit(store, offers, journal, "run")
        job = queue.claim()
        Worker(queue).execute(job)
        after = saved(queue, job)
    assert requests == ["https://example.com/article"]
    assert "other.example.org" not in lookups
    assert after["status"] == "interrupted" and after["error_code"] == "job_grant_revoked"
