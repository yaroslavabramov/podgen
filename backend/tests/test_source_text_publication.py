"""Private-byte collisions are unavailable extractions; real access denial stays fatal."""

import io
from uuid import uuid4

import pytest

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.persistence.database import query
from podgen.sources.acquisition import service
from podgen.sources.acquisition.store import AcquisitionStore
from podgen.sources.extraction.contracts import ExtractedDocument
from tests.source_acquisition_support import ARTICLE, Fetcher, document, setup


def protect(repo, project, text):
    blob = repo.save_blob(project, io.BytesIO(text.encode()), "text/plain; charset=utf-8")
    repo.append_runtime(
        project,
        RuntimeRef(record_kind="tool_execution", record_id=uuid4()),
        dict(private_blob=blob.model_dump(mode="json")),
        audience="evaluator",
    )
    return blob


@pytest.mark.parametrize("text", ["DSpace", ARTICLE], ids=["shell", "full-document"])
@pytest.mark.asyncio
async def test_private_text_is_not_published_and_browser_fallback_still_works(
    repo, scope, producer, monkeypatch, text
):
    monkeypatch.setattr(service, "_check_ssrf", lambda url: None)
    blob = protect(repo, scope[0], text)
    request, _ = setup(repo, scope, producer, enable_browser=True)
    direct = Fetcher({request.url: document("<html><p>Source page</p></html>", content_type="text/html")})
    browser = Fetcher({request.url: document("Readable fallback. " + ARTICLE)})

    class Extractor:
        async def extract(self, doc, profile, *, role):
            return ExtractedDocument(
                text if role == "original" else "Readable fallback. " + ARTICLE, "fixture", "1"
            )

    result = await service.acquire_source(
        repo, scope[0], request, fetcher=direct, browser_fetcher=browser, extractors=Extractor()
    )
    assert result.status == "available"
    original, fallback = result.sources
    assert original.status == "extraction_failed" and not original.representation_refs
    assert original.diagnostics == ["RestrictedExtraction:source_extraction_private_bytes"]
    assert fallback.status == "available"
    store = AcquisitionStore(repo, scope[0], request.operation_id)
    assert store.get("original:extracted") is None
    assert (
        await service.acquire_source(
            repo, scope[0], request, fetcher=direct, browser_fetcher=browser, extractors=Extractor()
        )
        == result
    )
    assert len(direct.calls) == len(browser.calls) == 1
    with pytest.raises(AccessDenied):
        repo.append_runtime(
            scope[0],
            RuntimeRef(record_kind="tool_execution", record_id=uuid4()),
            dict(blob=blob.model_dump(mode="json")),
            audience="project",
        )


@pytest.mark.asyncio
async def test_membership_lost_after_extraction_is_not_downgraded_to_source_failure(
    repo, scope, producer, monkeypatch
):
    monkeypatch.setattr(service, "_check_ssrf", lambda url: None)
    protect(repo, scope[0], "DSpace")
    request, _ = setup(repo, scope, producer, enable_browser=False)

    class Extractor:
        async def extract(self, *args, **kwargs):
            with repo.database.transaction() as tx:
                query(
                    tx,
                    "DELETE FROM project_members WHERE project_id=:p AND actor_id=:a",
                    p=scope[0],
                    a=repo.actor_id,
                )
            return ExtractedDocument("DSpace", "fixture", "1")

    with pytest.raises(AccessDenied):
        await service.acquire_source(repo, scope[0], request, fetcher=Fetcher(), extractors=Extractor())
    with repo.database.transaction() as tx:
        query(tx, "INSERT INTO project_members VALUES(:p,:a,'owner')", p=scope[0], a=repo.actor_id)
    store = AcquisitionStore(repo, scope[0], request.operation_id)
    assert store.get("result") is None and store.get("original:outcome") is None


@pytest.mark.asyncio
async def test_revoked_text_still_stops_acquisition(repo, scope, producer, monkeypatch):
    from podgen.persistence.dependencies import DependencyLedger
    from tests.factories import Factory

    monkeypatch.setattr(service, "_check_ssrf", lambda url: None)
    blob = protect(repo, scope[0], "DSpace")
    request, _ = setup(repo, scope, producer, enable_browser=False)
    anchor = Factory(repo, *scope, producer).make(
        "Policy", dict(policy_kind="data", rules=dict(fixture=True))
    )
    event = DependencyLedger(repo).invalidate(
        scope[0], anchor.ref, reason="SYNTHETIC independent byte revocation", category="quality"
    )
    with repo.database.transaction() as tx:
        query(
            tx,
            "INSERT INTO blob_access_revocations VALUES(:p,:sha,:event,'SYNTHETIC revoked text')",
            p=scope[0],
            sha=blob.sha256,
            event=event,
        )

    class Extractor:
        async def extract(self, *args, **kwargs):
            return ExtractedDocument("DSpace", "fixture", "1")

    with pytest.raises(AccessDenied):
        await service.acquire_source(repo, scope[0], request, fetcher=Fetcher(), extractors=Extractor())
    store = AcquisitionStore(repo, scope[0], request.operation_id)
    assert store.get("result") is None and store.get("original:outcome") is None
