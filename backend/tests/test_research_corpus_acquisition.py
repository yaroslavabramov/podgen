import asyncio
from uuid import uuid4

import pytest

from podgen.domain.acquisition import AcquisitionResult
from podgen.domain.errors import ContractError
from podgen.research.hosted.corpus_acquisition import CorpusAcquisition, acquire_corpus
from podgen.research.hosted.urls import document_url
from tests.hosted_research_support import MemoryJournal


def settings():
    policy = dict(kind="Policy", artifact_id=uuid4(), revision_id=uuid4())
    return CorpusAcquisition(
        profile_ref={**policy, "kind": "ProcessingProfile"},
        rights=dict(access_class="public_web", storage_policy_ref=policy, publication_policy_ref=policy),
    )


def completed(journal, urls):
    journal.put(
        "result", dict(status="completed", material=dict(reported_sources=[dict(url=url) for url in urls]))
    )


def outcome(journal, status="failed"):
    return AcquisitionResult(
        acquisition_record_ref=journal.ref("attempt"),
        sources=[],
        status=status,
        diagnostics=["saved outcome"],
    )


def test_entire_corpus_resumes_past_old_document_limit_and_deduplicates_transport_urls():
    journal, config, operation = MemoryJournal(), settings(), uuid4()
    urls = [f"https://example.org/doc/{i}" for i in range(70)]
    completed(journal, [*urls, urls[0] + "#heading", "https://EXAMPLE.org:443/doc/0", urls[1]])
    calls = []

    async def acquire(repo, project, request):
        calls.append(request.url)
        if len(calls) == 36:
            raise RuntimeError("interrupted before response")
        return outcome(journal)

    with pytest.raises(RuntimeError):
        asyncio.run(acquire_corpus(journal, operation, config, acquire=acquire))
    result = asyncio.run(acquire_corpus(journal, operation, config, acquire=acquire))
    assert len(calls) == 71
    assert calls.count(urls[0]) == calls.count(urls[-1]) == 1
    assert calls.count(urls[35]) == 2
    assert len(result["sources"]) == 72
    assert all(row["acquisition"]["status"] == "failed" for row in result["sources"])
    assert result == asyncio.run(acquire_corpus(journal, operation, config, acquire=acquire))
    assert len(calls) == 71


def test_reuse_prior_selections_keeps_failures_and_successes_without_http():
    journal, config, old_id = MemoryJournal(), settings(), uuid4()
    urls = ["https://example.org/a", "https://example.org/b"]
    completed(journal, urls)
    ref = journal.ref("result").model_dump(mode="json")
    journal.put(
        f"source-acquisition:{old_id}:selection",
        dict(selection=config.model_dump(mode="json"), report_ref=ref),
    )
    journal.put(
        f"source-acquisition:{old_id}:result",
        dict(
            sources=[
                dict(
                    reported_url=url,
                    report_ref=ref,
                    acquisition=outcome(journal, status).model_dump(mode="json"),
                )
                for url, status in zip(urls, ["available", "failed"], strict=True)
            ]
        ),
    )
    config = config.model_copy(update={"reuse_selection_ids": [old_id]})

    async def no_network(*args):
        pytest.fail("reusable documents must not be fetched again")

    result = asyncio.run(acquire_corpus(journal, uuid4(), config, acquire=no_network))
    assert [row["acquisition"]["status"] for row in result["sources"]] == ["available", "failed"]
    with pytest.raises(ContractError, match="policy_mismatch"):
        asyncio.run(
            acquire_corpus(
                journal,
                uuid4(),
                settings().model_copy(update={"reuse_selection_ids": [old_id]}),
                acquire=no_network,
            )
        )


def test_url_dedup_does_not_merge_query_or_path_variants():
    assert document_url("https://EXAMPLE.org:443/a?q=1#top") == "https://example.org/a?q=1"
    assert document_url("https://example.org/a?q=1") != document_url("https://example.org/a?q=2")
    assert document_url("https://example.org/A") != document_url("https://example.org/a")
    with pytest.raises(ContractError):
        document_url("file:///tmp/report")


def test_malformed_reported_link_records_failure_without_losing_other_documents():
    journal, config = MemoryJournal(), settings()
    completed(journal, ["https://example.org:bad/page", "https://example.org/valid"])
    calls = []

    async def acquire(repo, project, request):
        calls.append(request.url)
        return outcome(journal)

    result = asyncio.run(acquire_corpus(journal, uuid4(), config, acquire=acquire))
    assert calls == ["https://example.org/valid"]
    assert result["sources"][0]["acquisition"]["diagnostics"] == ["invalid_reported_source_url"]
    assert len(result["sources"]) == 2


def test_concurrent_failure_drains_active_documents_and_resumes_in_report_order():
    from podgen.research.hosted.corpus_documents import DOCUMENT_WORKERS

    journal, operation = MemoryJournal(), uuid4()
    urls = [f"https://example.org/{i}" for i in range(2 * DOCUMENT_WORKERS)]
    completed(journal, [*urls, urls[0] + "#anchor", urls[0]])
    config = settings()
    calls = []

    async def run():
        ready, release = asyncio.Event(), asyncio.Event()

        async def acquire(repo, project, request):
            calls.append(request.url)
            if len(calls) == DOCUMENT_WORKERS:
                ready.set()
            await ready.wait()
            if request.url == urls[0]:
                release.set()
                raise RuntimeError("lost connection")
            await release.wait()
            return outcome(journal)

        with pytest.raises(RuntimeError, match="lost connection"):
            await asyncio.wait_for(acquire_corpus(journal, operation, config, acquire=acquire), 10)
        assert calls == urls[:DOCUMENT_WORKERS]
        assert not journal.get(f"source-acquisition:{operation}:result")

        async def recover(repo, project, request):
            calls.append(request.url)
            return outcome(journal)

        result = await acquire_corpus(journal, operation, config, acquire=recover)
        assert calls == [*urls[:DOCUMENT_WORKERS], urls[0], *urls[DOCUMENT_WORKERS:]]
        assert [r["reported_url"] for r in result["sources"]] == [*urls, urls[0] + "#anchor"]
        assert len(result["sources"][0]["reported_occurrences"]) == 2

    asyncio.run(run())


@pytest.mark.parametrize("wrapped", [False, True])
def test_real_corpus_overlaps_fetches_and_serializes_extraction(repo, scope, producer, monkeypatch, wrapped):
    from podgen.research.hosted.journal import ResearchJournal
    from podgen.sources.acquisition import service
    from tests.source_acquisition_support import document, setup

    request, _ = setup(repo, scope, producer)
    config = CorpusAcquisition(profile_ref=request.profile_ref, rights=request.rights)
    journal = ResearchJournal(repo, scope[0], uuid4())
    urls = [f"https://example.org/article-{i}" for i in range(7)]
    completed(journal, urls)
    monkeypatch.setattr(service, "_check_ssrf", lambda url: None)
    original = service.DocumentExtractors.extract
    active_fetches = active_extractors = peak = 0
    entered = asyncio.Event()

    async def fetch(self, url, profile, **kwargs):
        nonlocal active_fetches, peak
        active_fetches += 1
        peak = max(peak, active_fetches)
        if active_fetches == 3:
            entered.set()
        await entered.wait()
        active_fetches -= 1
        return document(url=url)

    async def extract(self, *args, **kwargs):
        nonlocal active_extractors
        active_extractors += 1
        assert active_extractors == 1
        await asyncio.sleep(0)
        try:
            return await original(self, *args, **kwargs)
        finally:
            active_extractors -= 1

    monkeypatch.setattr(service.HttpSourceFetcher, "fetch", fetch)
    monkeypatch.setattr(service.DocumentExtractors, "extract", extract)
    operation = uuid4()
    slot = asyncio.Lock()

    async def adapter(repo, project, request):
        acquired = await service.acquire_source(repo, project, request, local_slot=slot)
        return AcquisitionResult.model_validate_json(acquired.model_dump_json())

    acquire = adapter if wrapped else service.acquire_source
    result = asyncio.run(asyncio.wait_for(acquire_corpus(journal, operation, config, acquire=acquire), 10))
    from podgen.domain.canonical import digest

    assert not journal.get_many(f"source-acquisition:{operation}:document:{digest(url)}" for url in urls)
    assert peak == 3 and [r["reported_url"] for r in result["sources"]] == urls
    assert all(r["acquisition"]["status"] == "available" for r in result["sources"])


def test_pause_during_overlapping_fetches_resumes_from_received_documents(repo, scope, producer, monkeypatch):
    from podgen.domain.dispatch import DispatchStopped, bind
    from podgen.research.hosted.journal import ResearchJournal
    from podgen.sources.acquisition import service
    from tests.source_acquisition_support import document, setup

    request, _ = setup(repo, scope, producer)
    journal, operation = ResearchJournal(repo, scope[0], uuid4()), uuid4()
    config = CorpusAcquisition(profile_ref=request.profile_ref, rights=request.rights)
    urls = [f"https://example.org/source-{i}" for i in range(5)]
    completed(journal, urls)
    monkeypatch.setattr(service, "_check_ssrf", lambda url: None)
    calls = []
    paused = asyncio.Event()

    async def fetch(self, url, profile, **kwargs):
        calls.append(url)
        if len(calls) == 3:
            paused.set()
        await paused.wait()
        return document(url=url)

    def guard(kind, identity):
        if paused.is_set():
            raise DispatchStopped()

    monkeypatch.setattr(service.HttpSourceFetcher, "fetch", fetch)

    async def run():
        with bind(guard), pytest.raises(DispatchStopped):
            await asyncio.wait_for(acquire_corpus(journal, operation, config), 10)
        assert calls == urls[:3] and journal.get(f"source-acquisition:{operation}:result") is None
        result = await acquire_corpus(journal, operation, config)
        assert sorted(calls) == sorted(urls)
        assert [row["reported_url"] for row in result["sources"]] == urls
        assert all(row["acquisition"]["status"] == "available" for row in result["sources"])

    asyncio.run(run())


def test_source_window_shares_admission_and_resumes_each_operation_independently(
    repo, scope, producer, monkeypatch
):
    from podgen.sources.acquisition import admission, service
    from podgen.sources.acquisition.batch import acquire_requests
    from tests.source_acquisition_support import document, setup

    request, _ = setup(repo, scope, producer)
    project = scope[0]
    requests = [
        request.model_copy(update=dict(operation_id=uuid4(), url=f"https://example.org/article-{n}"))
        for n in range(3)
    ]
    admitted, calls, results = [], [], {}
    start = admission.start

    def register(repo, project, jobs):
        admitted.append(len(jobs))
        return start(repo, project, jobs)

    async def fetch(self, url, profile, **kwargs):
        calls.append(url)
        return document(url=url)

    monkeypatch.setattr(admission, "start", register)
    monkeypatch.setattr(service, "_check_ssrf", lambda url: None)
    monkeypatch.setattr(service.HttpSourceFetcher, "fetch", fetch)
    first = asyncio.run(service.acquire_source(repo, project, requests[1]))
    asyncio.run(acquire_requests(repo, project, requests, results.__setitem__))
    assert results[requests[1].url] == first
    assert admitted == [1, 3]
    assert sorted(calls) == [r.url for r in requests]
    assert all(result.status == "available" for result in results.values())


@pytest.mark.asyncio
async def test_window_refills_while_first_url_is_still_downloading(repo, scope, producer, monkeypatch):
    from podgen.sources.acquisition import service
    from podgen.sources.acquisition.batch import DOCUMENT_WORKERS, acquire_requests
    from tests.source_acquisition_support import document, setup

    request, _ = setup(repo, scope, producer)
    requests = [
        request.model_copy(update=dict(operation_id=uuid4(), url=f"https://example.org/refill-{n}"))
        for n in range(DOCUMENT_WORKERS + 1)
    ]
    last_started = asyncio.Event()

    async def fetch(self, url, profile, **kwargs):
        if url == requests[0].url:
            await last_started.wait()
        if url == requests[-1].url:
            last_started.set()
        return document(url=url)

    monkeypatch.setattr(service, "_check_ssrf", lambda url: None)
    monkeypatch.setattr(service.HttpSourceFetcher, "fetch", fetch)
    results = {}
    await asyncio.wait_for(acquire_requests(repo, scope[0], requests, results.__setitem__), 10)
    assert len(results) == len(requests)
    assert last_started.is_set()


@pytest.mark.asyncio
async def test_document_window_retries_publication_without_repeating_external_work(
    repo, scope, producer, monkeypatch
):
    from podgen.persistence import artifact_batch
    from podgen.sources.acquisition import service
    from podgen.sources.acquisition.batch import acquire_requests
    from podgen.sources.acquisition.store import AcquisitionStore
    from tests.source_acquisition_support import document, setup

    request, _ = setup(repo, scope, producer)
    project = scope[0]
    requests = [
        request.model_copy(
            update=dict(operation_id=uuid4(), source_id=uuid4(), url=f"https://example.org/{i}")
        )
        for i in range(3)
    ]
    calls, extractions, results, publications = [], [], {}, []
    receipts = []
    publish, extract = artifact_batch.publish, service.DocumentExtractors.extract

    def interrupted(repo, tx, project, batch, **kwargs):
        values = publish(repo, tx, project, batch, **kwargs)
        if not batch.artifacts:
            receipts.append([node.journal.stage for node in batch.runtimes])
        if batch.artifacts:
            publications.append([node.kind for node in batch.artifacts])
            if len(publications) == 1:
                raise RuntimeError("interrupted publication")
        return values

    async def fetch(self, url, profile, **kwargs):
        calls.append(url)
        return document(url=url)

    async def count(self, body, *args, **kwargs):
        extractions.append(body.requested_url)
        return await extract(self, body, *args, **kwargs)

    monkeypatch.setattr(service, "_check_ssrf", lambda url: None)
    monkeypatch.setattr(service.HttpSourceFetcher, "fetch", fetch)
    monkeypatch.setattr(service.DocumentExtractors, "extract", count)
    monkeypatch.setattr(artifact_batch, "publish", interrupted)
    with pytest.raises(RuntimeError, match="interrupted publication"):
        await acquire_requests(repo, project, requests, results.__setitem__)
    assert not results
    for item in requests:
        store = AcquisitionStore(repo, project, item.operation_id)
        assert store.get("result") is None and store.get("original:outcome") is None
    await acquire_requests(repo, project, requests, results.__setitem__)
    assert sorted(calls) == sorted(extractions) == [r.url for r in requests]
    assert receipts == [[stage] * 3 for stage in ("request", "original", "extracted")]
    assert len(publications) == 2
    for kinds in publications:
        assert kinds.count("ProcessingProfile") == 1
        assert kinds.count("SourceRevision") == kinds.count("SourceRepresentation") == 3
    for item in requests:
        source = results[item.url].sources[0]
        assert source.source_revision_ref.artifact_id == item.source_id
        representation = repo.get(project, source.representation_refs[0])
        assert representation.payload["source_revision_ref"] == source.source_revision_ref.model_dump(
            mode="json"
        )


@pytest.mark.asyncio
async def test_cancelled_download_keeps_received_original_before_releasing_lock(
    repo, scope, producer, monkeypatch
):
    from podgen.sources.acquisition import service
    from podgen.sources.acquisition.batch import acquire_requests
    from podgen.sources.acquisition.store import AcquisitionStore
    from tests.source_acquisition_support import document, setup

    request, _ = setup(repo, scope, producer)
    jobs = [
        request.model_copy(
            update=dict(operation_id=uuid4(), source_id=uuid4(), url=f"https://example.org/{i}")
        )
        for i in range(3)
    ]
    calls, results = [], {}

    async def fetch(self, url, profile, **kwargs):
        calls.append(url)
        if url == jobs[0].url:
            asyncio.current_task().cancel()
        return document(url=url)

    monkeypatch.setattr(service, "_check_ssrf", lambda url: None)
    monkeypatch.setattr(service.HttpSourceFetcher, "fetch", fetch)
    with pytest.raises(asyncio.CancelledError):
        await acquire_requests(repo, scope[0], jobs, results.__setitem__)
    assert not results
    for job in jobs:
        store = AcquisitionStore(repo, scope[0], job.operation_id)
        assert store.get("original:original") is not None and store.get("result") is None
    await acquire_requests(repo, scope[0], jobs, results.__setitem__)
    assert sorted(calls) == sorted(results) == sorted(job.url for job in jobs)


@pytest.mark.asyncio
@pytest.mark.parametrize("withdraw_at", [1, 4])
async def test_source_withdrawal_stops_initial_and_refilled_downloads(
    repo, scope, producer, monkeypatch, withdraw_at
):
    from io import BytesIO

    from podgen.domain.contracts.common import RuntimeRef
    from podgen.domain.errors import AccessDenied
    from podgen.sources.acquisition import service
    from podgen.sources.acquisition.batch import acquire_requests
    from tests.authorization_helpers import withdraw_blob
    from tests.source_acquisition_support import document, setup

    project = scope[0]
    request, _ = setup(repo, scope, producer)
    blob = repo.save_blob(project, BytesIO(b"synthetic citation list"), "text/plain")
    origin = RuntimeRef(record_kind="tool_execution", record_id=uuid4())
    repo.append_runtime(project, origin, {"report": blob.model_dump(mode="json")})
    requests = [
        request.model_copy(
            update=dict(operation_id=uuid4(), source_id=uuid4(), url=f"https://example.org/report-{i}")
        )
        for i in range(4)
    ]
    calls = []
    starts = 0

    def check():
        nonlocal starts
        starts += 1
        if starts == withdraw_at:
            withdraw_blob(repo, project, blob)

    async def fetch(self, url, profile, **kwargs):
        calls.append(url)
        return document(url=url)

    monkeypatch.setattr(service, "_check_ssrf", lambda url: None)
    monkeypatch.setattr(service.HttpSourceFetcher, "fetch", fetch)
    with pytest.raises(AccessDenied):
        await acquire_requests(repo, project, requests, lambda *_: None, guard=check, source_ref=origin)
    assert calls == [r.url for r in requests[: withdraw_at - 1]]
