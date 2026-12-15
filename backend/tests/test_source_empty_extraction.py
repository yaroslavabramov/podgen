"""Unreadable documents must not publish empty text or abort corpus acquisition."""

import io
from uuid import uuid4

import pytest

from podgen.domain.contracts.common import BlobRef, RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.sources.acquisition import service
from podgen.sources.acquisition.store import AcquisitionStore
from tests.source_acquisition_support import ARTICLE, Fetcher, document, setup


@pytest.mark.parametrize("status,body", [(418, "<html><body></body></html>"), (200, " \n\t ")])
@pytest.mark.asyncio
async def test_empty_extraction_retains_original_without_publishing_protected_text(
    repo, scope, producer, monkeypatch, status, body
):
    monkeypatch.setattr(service, "_check_ssrf", lambda url: None)
    project = scope[0]
    empty = repo.save_blob(project, io.BytesIO(b""), "text/plain; charset=utf-8")
    repo.append_runtime(
        project,
        RuntimeRef(record_kind="tool_execution", record_id=uuid4()),
        dict(private_blob=empty.model_dump(mode="json")),
        audience="evaluator",
    )
    request, _ = setup(repo, scope, producer, enable_browser=False)
    fetcher = Fetcher({request.url: document(body, status=status, content_type="text/html")})
    result = await service.acquire_source(repo, project, request, fetcher=fetcher)
    assert result.status == "unavailable"
    source = result.sources[0]
    assert source.status == "extraction_failed" and not source.representation_refs
    assert source.diagnostics == ["ValueError:source_extraction_empty"]
    revision = repo.get(project, source.source_revision_ref).payload
    assert (
        repo.read_blob(project, source.source_revision_ref, BlobRef.model_validate(revision["original_blob"]))
        == body.encode()
    )
    store = AcquisitionStore(repo, project, request.operation_id)
    assert store.get("original:extracted") is None
    assert await service.acquire_source(repo, project, request, fetcher=fetcher) == result
    assert len(fetcher.calls) == 1
    # Empty extraction does not weaken the existing private-byte boundary.
    with pytest.raises(AccessDenied):
        repo.append_runtime(
            project,
            RuntimeRef(record_kind="tool_execution", record_id=uuid4()),
            dict(blob=empty.model_dump(mode="json")),
            audience="project",
        )


@pytest.mark.asyncio
async def test_empty_original_uses_browser_fallback_and_replays_without_fetching(
    repo, scope, producer, monkeypatch
):
    monkeypatch.setattr(service, "_check_ssrf", lambda url: None)
    request, _ = setup(repo, scope, producer, enable_browser=True)
    direct = Fetcher(
        {request.url: document("<html><body></body></html>", status=418, content_type="text/html")}
    )
    browser = Fetcher({request.url: document(ARTICLE)})
    result = await service.acquire_source(repo, scope[0], request, fetcher=direct, browser_fetcher=browser)
    assert result.status == "available"
    assert [(s.role, s.status) for s in result.sources] == [
        ("original", "extraction_failed"),
        ("browser", "available"),
    ]
    assert (
        await service.acquire_source(repo, scope[0], request, fetcher=direct, browser_fetcher=browser)
        == result
    )
    assert len(direct.calls) == len(browser.calls) == 1


@pytest.mark.parametrize("blocked_text", ["", "DSpace"])
@pytest.mark.asyncio
async def test_corpus_completes_with_unpublishable_and_readable_sources(
    repo, scope, producer, monkeypatch, blocked_text
):
    from podgen.research.hosted.corpus_acquisition import CorpusAcquisition, acquire_corpus
    from tests.hosted_research_support import MemoryJournal

    monkeypatch.setattr(service, "_check_ssrf", lambda url: None)
    request, _ = setup(repo, scope, producer, enable_browser=False)
    protected = repo.save_blob(scope[0], io.BytesIO(blocked_text.encode()), "text/plain; charset=utf-8")
    repo.append_runtime(
        scope[0],
        RuntimeRef(record_kind="tool_execution", record_id=uuid4()),
        dict(private_blob=protected.model_dump(mode="json")),
        audience="evaluator",
    )
    journal = MemoryJournal()
    journal.repo, journal.project = repo, scope[0]
    urls = [request.url, "https://example.com/readable"]
    journal.put(
        "result", dict(status="completed", material=dict(reported_sources=[dict(url=url) for url in urls]))
    )
    fetcher = Fetcher(
        {
            urls[0]: document(
                "<html><body>" + blocked_text + "</body></html>", status=418, content_type="text/html"
            ),
            urls[1]: document(ARTICLE, url=urls[1]),
        }
    )

    async def acquire(repo, project, request):
        return await service.acquire_source(repo, project, request, fetcher=fetcher)

    config = CorpusAcquisition(profile_ref=request.profile_ref, rights=request.rights)
    operation = uuid4()
    result = await acquire_corpus(journal, operation, config, acquire=acquire)
    assert [row["acquisition"]["status"] for row in result["sources"]] == ["unavailable", "available"]
    assert await acquire_corpus(journal, operation, config, acquire=acquire) == result
    assert len(fetcher.calls) == 2
