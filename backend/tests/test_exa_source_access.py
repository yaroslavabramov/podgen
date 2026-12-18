"""Real archive permissions around the Exa handoff, using offline transports."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from podgen.domain.contracts.common import BlobRef
from podgen.domain.dispatch import bind
from podgen.domain.errors import AccessDenied
from podgen.episodes.production.research import source_loader
from podgen.persistence.database import query
from podgen.research.exa import pages
from podgen.research.exa.agent import INSTRUCTIONS, Agent
from podgen.research.exa.contents import VERSION, costs
from podgen.research.hosted.contracts import Approval, ExaProfile, ResearchConfig
from podgen.research.hosted.journal import ResearchJournal
from podgen.research.hosted.service import advance, prepare
from tests.authorization_helpers import withdraw_blob
from tests.support.exa_production import Exa


@pytest.fixture
def journal(repo, scope, monkeypatch):
    monkeypatch.setenv("EXA_API_KEY", "fixture")
    monkeypatch.setattr(pages, "_check_ssrf", lambda _: None)
    journal = ResearchJournal(repo, scope[0], uuid4())
    anchor = BlobRef.model_validate(journal.blob(b"withdrawal anchor", "text/plain"))
    journal.withdrawal = withdraw_blob(repo, scope[0], anchor)
    return journal


def restrict(journal, key, field="raw_response_blob"):
    """Withdraw the saved bytes without another repository read."""
    blob = journal.get(key)[field]
    with journal.repo.database.transaction() as tx:
        query(
            tx,
            "INSERT INTO blob_access_revocations VALUES(:p,:sha,:event,'Withdrawn in test')",
            p=journal.project,
            sha=blob["sha256"],
            event=journal.withdrawal,
        )


@pytest.mark.parametrize("withdrawn", ["exchange:1:receipt", "exchange:2:receipt"])
def test_followup_checks_receipt_before_polling_or_opening_materials(journal, monkeypatch, withdrawn):
    config = ResearchConfig(
        run_id=journal.run_id,
        instructions=INSTRUCTIONS,
        assignment=dict(
            user_request="Question for plan?", output_language="en", scope=dict(source_mode="open_web")
        ),
        profile=ExaProfile(),
    )
    prepare(journal, config)
    original = journal.exchange

    def exchange(key, *args, **kwargs):
        ref = original(key, *args, **kwargs)
        if key == withdrawn:
            restrict(journal, key)
        return ref

    monkeypatch.setattr(journal, "exchange", exchange)
    client = Exa()
    agent = Agent(client, lambda *_: pytest.fail("Unauthorized links reached the source reader"))

    def run():
        return advance(
            journal,
            None,
            exa_factory=lambda *_: agent,
            approval_if_missing=lambda h: Approval(
                request_hash=h, reason="Offline test", accepts_variable_provider_cost=True
            ),
        )

    assert run()["state"] == "in_progress"
    for _ in range(2):
        with pytest.raises(AccessDenied):
            run()
    expected = [("submit", "low")]
    if withdrawn == "exchange:2:receipt":
        expected.append(("get", "agent_run_1"))
    else:
        assert journal.get("agent-fee") is None
    assert client.calls == expected
    assert journal.get("result") is None


@pytest.mark.asyncio
@pytest.mark.parametrize("when", ["before_dns", "in_flight", "after_receipt", "between_batches"])
async def test_withdrawal_stops_page_processing_and_all_later_requests(journal, monkeypatch, when):
    urls = [f"https://example.org/{n}" for n in range(12)]
    journal.put("result", dict(report_text_blob=journal.blob(b"Report", "text/markdown")))
    original = journal.exchange
    lookups, processed = [], []
    monkeypatch.setattr(pages, "_check_ssrf", lookups.append)

    def exchange(key, *args, **kwargs):
        ref = original(key, *args, **kwargs)
        if when == "after_receipt" and key == "contents:0:receipt":
            restrict(journal, key)
        return ref

    class Client(Exa):
        def contents(self, body):
            if when == "in_flight" and not self.calls:
                restrict(journal, "result", "report_text_blob")
            return super().contents(body)

    async def process(url, acquire):
        processed.append(url)
        if when == "between_batches" and len(processed) == 10:
            restrict(journal, "result", "report_text_blob")

    client = Client()
    loader = source_loader(journal, VERSION, journal.run_id, client, lambda: None, None)
    monkeypatch.setattr(loader.journal, "exchange", exchange)
    if when == "before_dns":
        restrict(journal, "result", "report_text_blob")
    with pytest.raises(AccessDenied):
        await loader.acquire_batch(urls, process)
    assert processed == (urls[:10] if when == "between_batches" else [])
    if when == "before_dns":
        assert not lookups and not client.calls
    else:
        assert client.calls == [("contents", urls[:10])]
    if when in ("in_flight", "between_batches"):
        # A withdrawal during the paid request must not discard its receipt.
        assert costs(journal) == dict(batches=1, known_usd=0.01, unpriced_batches=0)
    assert journal.get("contents:1:intent") is None


@pytest.mark.asyncio
async def test_authorized_contents_resume_uses_both_saved_batches(journal, monkeypatch):
    urls = [f"https://example.org/{n}" for n in range(12)]
    journal.put("result", dict(report_text_blob=journal.blob(b"Report", "text/markdown")))
    client = Exa()
    loader = source_loader(journal, VERSION, journal.run_id, client, lambda: None, None)
    processed = []

    async def persist(repo, project, request, *, fetcher, extractors, local_slot):
        return await fetcher.fetch(request.url, None)

    async def process(url, acquire):
        document = await acquire(journal.repo, journal.project, SimpleNamespace(url=url))
        processed.append(document.requested_url)

    monkeypatch.setattr("podgen.research.exa.contents.acquire_source", persist)
    dispatches = []
    with bind(lambda action, identity: dispatches.append((action, identity))):
        await loader.acquire_batch(urls, process)
        await loader.acquire_batch(urls, process)
    assert dispatches == [("exa_contents", f"{journal.run_id}:contents:{i}") for i in range(2)]
    assert processed == urls * 2
    assert client.calls == [("contents", urls[:10]), ("contents", urls[10:])]
    assert costs(journal) == dict(batches=2, known_usd=0.012, unpriced_batches=0)


@pytest.mark.asyncio
async def test_remote_replay_rechecks_report_after_releasing_snapshot(journal, monkeypatch):
    journal.put("result", dict(report_text_blob=journal.blob(b"Report", "text/markdown")))
    urls = ["https://example.org/story"]
    client, processed = Exa(), []

    async def process(url, acquire):
        processed.append(url)

    await source_loader(journal, VERSION, journal.run_id, client, lambda: None, None).acquire_batch(
        urls, process
    )
    objects = journal.repo.objects

    class Remote:
        def read(self, project, ref):
            # This test owns no advisory lock. The metadata connection must
            # have been returned before the remote object transfer begins.
            assert journal.repo.database.engine.pool.checkedout() == 0
            restrict(journal, "result", "report_text_blob")
            return objects.read(project, ref)

    monkeypatch.setattr(journal.repo, "objects", Remote())
    resumed = source_loader(journal, VERSION, journal.run_id, client, lambda: None, None)
    with pytest.raises(AccessDenied):
        await resumed.acquire_batch(urls, process)
    assert processed == urls and client.calls == [("contents", urls)]
