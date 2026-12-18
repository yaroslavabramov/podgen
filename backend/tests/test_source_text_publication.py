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
from tests.source_acquisition_support import Fetcher, setup


def protect(repo, project, text):
    blob = repo.save_blob(project, io.BytesIO(text.encode()), "text/plain; charset=utf-8")
    repo.append_runtime(
        project,
        RuntimeRef(record_kind="tool_execution", record_id=uuid4()),
        dict(private_blob=blob.model_dump(mode="json")),
        audience="private",
    )
    return blob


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
    from podgen.persistence.privacy import withdraw_source
    from tests.factories import Factory

    monkeypatch.setattr(service, "_check_ssrf", lambda url: None)
    blob = protect(repo, scope[0], "DSpace")
    request, _ = setup(repo, scope, producer, enable_browser=False)
    anchor = Factory(repo, *scope, producer).make(
        "Policy", dict(policy_kind="data", rules=dict(fixture=True))
    )
    event = withdraw_source(repo, scope[0], anchor.ref, reason="SYNTHETIC independent byte revocation")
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
