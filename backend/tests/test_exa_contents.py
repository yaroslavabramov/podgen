"""Offline provider boundary, batch replay and Google citation tests."""

import json
from types import SimpleNamespace

import httpx
import pytest

from podgen.research.exa import pages
from podgen.research.exa.client import Client
from podgen.research.exa.contents import Contents, costs
from podgen.research.hosted.transport import Response
from tests.hosted_research_support import MemoryJournal
from tests.source_acquisition_support import ARTICLE


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(pages, "_check_ssrf", lambda url: None)
    monkeypatch.setenv("EXA_API_KEY", "fixture")


@pytest.fixture
def journal():
    journal = MemoryJournal()
    journal.put("result", dict(status="completed"))
    return journal


@pytest.mark.asyncio
async def test_google_redirects_resolved_once_and_opaque_token_kept_local(journal, monkeypatch):
    direct = "https://example.org/story"
    redirect = pages.GEMINI_REDIRECT + "token"
    gets, posts = [], []

    def hop(request):
        gets.append(str(request.url))
        return httpx.Response(302, headers={"Location": direct})

    def contents(body):
        posts.append(body)
        return Response(200, {}, b'{"results":[]}')

    monkeypatch.setattr(pages, "GuardedTransport", lambda: httpx.MockTransport(hop))
    loader = Contents(journal, SimpleNamespace(contents=contents), lambda: None, source_key="result")
    called = []

    async def process(url, acquire):
        called.append(url)

    await loader.acquire_batch([direct, redirect], process)
    await loader.acquire_batch([redirect], process)
    assert gets == [redirect] and posts == [dict(urls=[direct], text=True)]
    assert called == [direct, redirect, redirect]
    assert costs(journal)["unpriced_batches"] == 1


@pytest.mark.asyncio
async def test_batched_pages_bind_by_url_and_resume_from_partial_results(journal, monkeypatch):
    urls = [f"https://example.org/{n}" for n in range(12)]
    posts, fallback, saved = [], [], {}

    def contents(body):
        posts.append(body["urls"])
        rows = [dict(url=u, text=u + ARTICLE) for u in reversed(body["urls"]) if u != urls[2]]
        rows.append(dict(url=urls[2], text="Login"))
        rows.append(dict(url="https://other.example.org/", text=ARTICLE))
        return Response(200, {}, json.dumps(dict(results=rows, costDollars=dict(total=0.01))).encode())

    async def native(repo, project, request):
        fallback.append(request.url)
        return "native"

    async def persist(repo, project, request, *, fetcher, extractors, local_slot):
        doc = await fetcher.fetch(request.url, None)
        assert doc.acquired_at.endswith("Z")
        return doc.body.decode()

    monkeypatch.setattr("podgen.research.exa.contents.acquire_source", persist)
    loader = Contents(journal, SimpleNamespace(contents=contents), lambda: None, native, source_key="result")

    async def process(url, acquire):
        saved[url] = await acquire(None, None, SimpleNamespace(url=url))

    await loader.acquire_batch(urls, process)
    await loader.acquire_batch([urls[3], urls[11]], process)
    assert posts == [urls[:10], urls[10:]]
    assert fallback == [urls[2]]
    assert saved == {u: "native" if u == urls[2] else u + ARTICLE for u in urls}
    assert costs(journal) == dict(known_usd=0.02, unpriced_batches=0, batches=2)


@pytest.mark.asyncio
async def test_uncertain_post_falls_back_without_rebilling(journal):
    attempts, native_calls = [], []

    def interrupted(body):
        attempts.append(body)
        raise RuntimeError("interrupted")

    async def native(repo, project, request):
        native_calls.append(request.url)

    async def process(url, acquire):
        await acquire(None, None, SimpleNamespace(url=url))

    urls = ["https://example.org/page"]
    loader = Contents(
        journal, SimpleNamespace(contents=interrupted), lambda: None, native, source_key="result"
    )
    with pytest.raises(RuntimeError, match="interrupted"):
        await loader.acquire_batch(urls, process)
    await loader.acquire_batch(urls, process)
    assert native_calls == urls and len(attempts) == costs(journal)["unpriced_batches"] == 1


def test_agent_and_contents_http_requests(monkeypatch):
    calls = []
    real = httpx.Client

    def handle(request):
        assert request.headers["x-api-key"] == "fixture"
        assert "x-goog-api-key" not in request.headers
        assert request.url.host == "api.exa.ai"
        calls.append((request.method, request.url.path))
        return httpx.Response(200, json={})

    monkeypatch.setattr(httpx, "Client", lambda **opts: real(transport=httpx.MockTransport(handle), **opts))
    client = Client()
    client.submit({"body": {"effort": "low"}}, "fixture")
    client.get({}, "agent_run_1", "fixture")
    client.contents({"urls": ["https://example.org/"], "text": True})
    assert calls == [("POST", "/agent/runs"), ("GET", "/agent/runs/agent_run_1"), ("POST", "/contents")]


@pytest.mark.asyncio
async def test_pause_before_google_redirect_preserves_original_error():
    checks = []

    def pause():
        checks.append(True)
        if len(checks) == 2:
            raise RuntimeError("episode paused")

    with pytest.raises(RuntimeError, match="episode paused"):
        await pages.targets([pages.GEMINI_REDIRECT + "opaque"], pause, batch_size=1)
