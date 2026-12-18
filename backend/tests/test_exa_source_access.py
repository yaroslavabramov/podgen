"""Real archive permissions around the Exa handoff, using offline transports."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from podgen.domain.dispatch import bind
from podgen.episodes.production.research import source_loader
from podgen.research.exa import pages
from podgen.research.exa.contents import VERSION, costs
from podgen.research.hosted.journal import ResearchJournal
from tests.support.exa_production import Exa


@pytest.fixture
def journal(repo, scope, monkeypatch):
    monkeypatch.setenv("EXA_API_KEY", "fixture")
    monkeypatch.setattr(pages, "_check_ssrf", lambda _: None)
    return ResearchJournal(repo, scope[0], uuid4())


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
