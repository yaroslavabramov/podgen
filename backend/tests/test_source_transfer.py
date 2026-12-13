"""Streaming deadlines, representation-safe continuation and terminal replay."""

import asyncio
import gzip

import httpx
import pytest

from podgen.domain.errors import Conflict
from podgen.runtime.dispatch import DispatchStopped, bind
from podgen.sources.acquisition import network, service
from podgen.sources.acquisition.contracts import CURRENT_REQUEST, LEGACY_REQUEST, AcquisitionProfile
from podgen.sources.acquisition.http import HttpSourceFetcher
from podgen.sources.acquisition.store import AcquisitionStore
from podgen.sources.acquisition.transfer import ByteLimitExceeded, IncompleteTransfer
from tests.source_acquisition_support import Fetcher, document

URL = "https://example.com/article"


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    monkeypatch.setattr(
        network, "_resolve_host_infos", lambda host: [(None, None, None, None, ("93.184.216.34", 0))]
    )


class Stream(httpx.AsyncByteStream):
    def __init__(self, *steps):
        self.steps = steps
        self.closed = False

    async def __aiter__(self):
        for step in self.steps:
            if isinstance(step, Exception):
                raise step
            if isinstance(step, float):
                await asyncio.sleep(step)
            else:
                yield step

    async def aclose(self):
        self.closed = True


@pytest.mark.asyncio
async def test_slow_progress_outlives_initial_deadline_but_idle_and_trickle_are_bounded(monkeypatch):
    def fetch(stream, legacy=False):
        return HttpSourceFetcher(
            legacy=legacy, transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=stream))
        ).fetch(URL, AcquisitionProfile(timeout_seconds=0.12))

    def slow():
        return Stream(*([0.04, b"abc"] * 5))

    assert (await fetch(slow())).body == b"abc" * 5
    with pytest.raises(TimeoutError):
        await fetch(slow(), legacy=True)
    with pytest.raises(IncompleteTransfer, match="received=3"):
        await fetch(Stream(b"abc", 1.0))
    monkeypatch.setattr("podgen.sources.acquisition.http.MAX_TRANSFER_SECONDS", 0.12)
    with pytest.raises(TimeoutError):
        await fetch(slow())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "version",
    [
        {"etag": '"strong"'},
        {"last-modified": "Mon, 19 Mar 2018 13:02:03 GMT", "date": "Mon, 19 Mar 2018 13:03:04 GMT"},
    ],
)
async def test_interrupted_body_only_requests_verified_tail(version):
    calls, dispatch = [], []
    first = Stream(b"abc", httpx.ReadError("interrupted"))

    def serve(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(200, headers={**version, "content-length": "6"}, stream=first)
        assert first.closed
        assert request.headers["range"] == "bytes=3-"
        assert request.headers["if-range"] == version.get("etag", version.get("last-modified"))
        return httpx.Response(206, headers={**version, "content-range": "bytes 3-5/6"}, stream=Stream(b"def"))

    with bind(lambda kind, key: dispatch.append((kind, key))):
        result = await HttpSourceFetcher(transport=httpx.MockTransport(serve), identity="op:original").fetch(
            URL, AcquisitionProfile()
        )
    assert len(calls) == 2 and result.body == b"abcdef"
    assert result.limitations == ["http_range_resumed_at_byte_3"]
    assert dispatch == [("source_fetch", "op:original")]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case", ["weak", "changed", "ignored", "offset", "truncated", "failed", "stopped", "unsolicited"]
)
async def test_never_splice_a_different_version_or_publish_partial_bytes(case):
    calls = []

    def serve(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(
                206 if case == "unsolicited" else 200,
                headers={"etag": 'W/"v"' if case == "weak" else '"v"', "content-length": "6"},
                stream=Stream(b"abc"),
            )
        if case == "failed":
            raise httpx.ConnectError("offline")
        return httpx.Response(
            200 if case == "ignored" else 206,
            headers={
                "etag": '"other"' if case == "changed" else '"v"',
                "content-range": "bytes 2-5/6" if case == "offset" else "bytes 3-5/6",
            },
            stream=Stream(b"de" if case == "truncated" else b"def"),
        )

    def guard(*args):
        if case == "stopped":
            raise DispatchStopped()

    with bind(guard), pytest.raises(DispatchStopped if case == "stopped" else IncompleteTransfer):
        await HttpSourceFetcher(transport=httpx.MockTransport(serve)).fetch(URL, AcquisitionProfile())
    assert len(calls) == (1 if case in ("weak", "stopped", "unsolicited") else 2)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure",
    [
        TimeoutError(),
        httpx.ReadTimeout("timeout"),
        ByteLimitExceeded("source_declared_byte_limit"),
        IncompleteTransfer("source_range_not_verified"),
        document(gzip.compress(b"x" * 1000)),
    ],
)
async def test_terminal_transfer_does_not_refetch_through_browser_or_reader(
    repo, scope, producer, monkeypatch, failure
):
    from tests.source_acquisition_support import setup

    monkeypatch.setenv("JINA_API_KEY", "test")
    request, _ = setup(repo, scope, producer, max_bytes=128, enable_jina=True)
    if hasattr(failure, "headers"):
        failure.headers["content-encoding"] = "gzip"
    fetcher = Fetcher({URL: failure})
    browser = Fetcher()

    async def run():
        return await service.acquire_source(repo, scope[0], request, fetcher=fetcher, browser_fetcher=browser)

    result = await run()
    assert result.status in ("failed", "unavailable")
    assert await run() == result
    assert len(fetcher.calls) == 1 and not browser.calls


@pytest.mark.asyncio
async def test_resume_keeps_legacy_timeout_fallback_and_checks_explicit_version(repo, scope, producer):
    from tests.source_acquisition_support import setup

    request, _ = setup(repo, scope, producer)
    store = AcquisitionStore(repo, scope[0], request.operation_id)
    store.put("request", dict(request.model_dump(mode="json"), contract=LEGACY_REQUEST))
    browser = Fetcher()
    result = await service.acquire_source(
        repo, scope[0], request, fetcher=Fetcher({URL: TimeoutError()}), browser_fetcher=browser
    )
    assert result.status == "available" and len(browser.calls) == 1
    with pytest.raises(Conflict, match="record_changed"):
        await service.acquire_source(repo, scope[0], request.model_copy(update={"contract": CURRENT_REQUEST}))


@pytest.mark.asyncio
async def test_range_publication_replays_exact_original_without_new_network_calls(repo, scope, producer):
    from podgen.domain.contracts.common import BlobRef
    from tests.source_acquisition_support import ARTICLE, setup

    request, _ = setup(repo, scope, producer)
    data = ARTICLE.encode()
    headers = {"etag": '"revision"', "content-type": "text/plain"}
    calls = []

    def respond(req):
        calls.append(req)
        if len(calls) == 1:
            return httpx.Response(
                200,
                headers={**headers, "content-length": str(len(data))},
                stream=Stream(data[:-1], ConnectionResetError()),
            )
        assert req.headers["range"] == f"bytes={len(data) - 1}-"
        return httpx.Response(
            206,
            headers={**headers, "content-range": f"bytes {len(data) - 1}-{len(data) - 1}/{len(data)}"},
            stream=Stream(data[-1:]),
        )

    fetcher = HttpSourceFetcher(transport=httpx.MockTransport(respond))
    result = await service.acquire_source(repo, scope[0], request, fetcher=fetcher)
    assert result.status == "available"
    store = AcquisitionStore(repo, scope[0], request.operation_id)
    saved = store.get("original:original")
    assert saved["status_code"] == 200 and saved["limitations"] == [
        f"http_range_resumed_at_byte_{len(data) - 1}"
    ]
    assert store.bytes("original:original", BlobRef.model_validate(saved["original_blob"])) == data
    assert await service.acquire_source(repo, scope[0], request, fetcher=fetcher) == result
    assert len(calls) == 2
