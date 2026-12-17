"""Received bodies obey the same public-byte boundary as extracted text."""

import io
from uuid import uuid4

import pytest

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.sources.acquisition import service
from podgen.sources.acquisition.store import AcquisitionStore
from tests.source_acquisition_support import ARTICLE, Fetcher, document, setup


@pytest.mark.parametrize("body,status", [(b"", 406), (b"DSpace", 200)])
@pytest.mark.parametrize("fallback", [False, True])
@pytest.mark.asyncio
async def test_unpublishable_received_body_uses_durable_failure_and_optional_fallback(
    repo, scope, producer, monkeypatch, body, status, fallback
):
    monkeypatch.setattr(service, "_check_ssrf", lambda url: None)
    blob = repo.save_blob(scope[0], io.BytesIO(body), "text/plain")
    repo.append_runtime(
        scope[0],
        RuntimeRef(record_kind="tool_execution", record_id=uuid4()),
        dict(private_blob=blob.model_dump(mode="json")),
        audience="evaluator",
    )
    request, _ = setup(repo, scope, producer, enable_browser=fallback)
    direct = Fetcher({request.url: document(body, status=status, content_type="text/plain")})
    browser = Fetcher({request.url: document(ARTICLE)})
    result = await service.acquire_source(repo, scope[0], request, fetcher=direct, browser_fetcher=browser)
    assert result.status == ("available" if fallback else "failed")
    assert result.diagnostics == ["RestrictedSourceBytes:source_bytes_private"]
    assert [source.role for source in result.sources] == (["browser"] if fallback else [])
    store = AcquisitionStore(repo, scope[0], request.operation_id)
    assert store.get("original:original") is None
    assert store.get("original:extracted") is None
    assert store.get("original:outcome") == dict(source=None, diagnostics=result.diagnostics)
    assert (
        await service.acquire_source(repo, scope[0], request, fetcher=direct, browser_fetcher=browser)
        == result
    )
    assert len(direct.calls) == 1 and len(browser.calls) == int(fallback)
    # Source recovery neither declassifies nor exposes the rejected bytes.
    with pytest.raises(AccessDenied):
        repo.append_runtime(
            scope[0],
            RuntimeRef(record_kind="tool_execution", record_id=uuid4()),
            dict(blob=blob.model_dump(mode="json")),
            audience="project",
        )


def test_complete_material_preparation_handles_all_unpublishable_stages(repo, scope, producer, monkeypatch):
    import asyncio
    import json
    from pathlib import Path

    from podgen.research.hosted.journal import ResearchJournal
    from podgen.research.hosted.material import report as parse_report
    from podgen.research.materials.preparation import prepare_complete_materials
    from podgen.runtime.evaluation.research_inputs import load_materials

    monkeypatch.setattr(service, "_check_ssrf", lambda url: None)
    for raw in [b"", b"DSpace"]:
        blob = repo.save_blob(scope[0], io.BytesIO(raw), "text/plain")
        repo.append_runtime(
            scope[0],
            RuntimeRef(record_kind="tool_execution", record_id=uuid4()),
            dict(private_blob=blob.model_dump(mode="json")),
            audience="evaluator",
        )
    request, _ = setup(repo, scope, producer, enable_browser=False)
    urls = [f"https://example.com/doc/{i}" for i in range(5)]
    journal = ResearchJournal(repo, scope[0], uuid4())
    journal.put("manifest", dict(config=dict(assignment=dict(user_request="Synthetic question"))))
    report = (
        "# Research\n\nA supported explanation. [cite: 5]\n\n**Sources:**\n"
        + "\n".join(f"{i}. [Document {i}]({url})" for i, url in enumerate(urls, 1))
        + "\n"
    )
    material = parse_report(dict(steps=[dict(type="model_output", content=[dict(type="text", text=report)])]))
    material.pop("text")
    journal.put(
        "result",
        dict(
            status="completed",
            report_text_blob=journal.blob(report.encode(), "text/markdown"),
            material=material,
        ),
    )
    fetcher = Fetcher(
        {
            urls[0]: document(b"", url=urls[0], status=406),
            urls[1]: document("DSpace", url=urls[1]),
            urls[2]: document("<html></html>", url=urls[2], content_type="text/html"),
            urls[3]: document("<html><body>DSpace</body></html>", url=urls[3], content_type="text/html"),
            urls[4]: document(ARTICLE, url=urls[4]),
        }
    )
    assignment = json.loads(
        (Path(__file__).resolve().parents[2] / "evals/editorial-inputs/v1/snow-pump/shared.json").read_text()
    )["assignment"]
    config = dict(
        operation_id=uuid4(),
        research_run_id=journal.run_id,
        assignment=assignment,
        acquisition=dict(profile_ref=request.profile_ref, rights=request.rights),
    )

    async def acquire(repo, project, request):
        return await service.acquire_source(repo, project, request, fetcher=fetcher)

    ref = asyncio.run(prepare_complete_materials(repo, scope[0], config, acquire=acquire))
    materials = load_materials(repo, scope[0], ref, case_id=assignment["key"])
    assert [source.status for source in materials.packet.sources] == ["unavailable"] * 4 + ["available"]
    assert len(materials.packet.documents) == 2  # Full report and the readable source.
    assert asyncio.run(prepare_complete_materials(repo, scope[0], config, acquire=acquire)) == ref
    assert len(fetcher.calls) == 5


@pytest.mark.asyncio
async def test_one_private_body_does_not_discard_sibling_receipts(repo, scope, producer, monkeypatch):
    from podgen.sources.acquisition.batch import acquire_requests

    project = scope[0]
    private = b"private content"
    blob = repo.save_blob(project, io.BytesIO(private), "text/plain")
    repo.append_runtime(
        project,
        RuntimeRef(record_kind="tool_execution", record_id=uuid4()),
        dict(private_blob=blob.model_dump(mode="json")),
        audience="evaluator",
    )
    request, _ = setup(repo, scope, producer, enable_browser=False)
    jobs = [
        request.model_copy(
            update=dict(operation_id=uuid4(), source_id=uuid4(), url=f"https://example.org/item-{i}")
        )
        for i in range(3)
    ]
    calls = []

    async def fetch(self, url, profile, **kwargs):
        calls.append(url)
        return document(private if url == jobs[1].url else ARTICLE, url=url)

    monkeypatch.setattr(service, "_check_ssrf", lambda url: None)
    monkeypatch.setattr(service.HttpSourceFetcher, "fetch", fetch)
    results = {}
    for _ in range(2):
        await acquire_requests(repo, project, jobs, results.__setitem__)
        assert [results[j.url].status for j in jobs] == ["available", "failed", "available"]
        assert results[jobs[1].url].diagnostics == ["RestrictedSourceBytes:source_bytes_private"]
    assert sorted(calls) == sorted(j.url for j in jobs)
    assert AcquisitionStore(repo, project, jobs[1].operation_id).get("original:original") is None
