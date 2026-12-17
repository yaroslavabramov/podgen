"""Bounded downloads with one local browser/extractor slot per operation."""

import asyncio
from itertools import batched

from .service import acquire_source

# Each active acquisition may retain a full body.
DOCUMENT_WORKERS = 3
# A window holds only metadata, byte proofs and advisory keys. Slow downloads
# must not leave the other two workers idle after the first three URLs.
ADMISSION_WINDOW = 10


async def download_documents(repo, project, requests, acquire, completed, *, guard=None):
    """Share one download path across a corpus and subsequent material requests."""
    if not requests:
        return

    async def native(urls, transport=None, *, source_ref=None):
        await acquire_requests(
            repo,
            project,
            (requests[url] for url in urls),
            completed,
            transport=transport,
            guard=guard,
            source_ref=source_ref,
        )

    async def process(url, loader):
        if guard is not None:
            guard()
        completed(url, await loader(repo, project, requests[url]))

    if acquire is acquire_source:
        return await native(requests)
    batch = getattr(acquire, "acquire_batch", None)
    if batch is not None:
        return await batch(list(requests), process, documents=native)
    await run_batch(requests, acquire, process)


async def run_batch(items, acquire, process):
    await _run(items, lambda item: process(item, acquire))


async def _run(items, process):
    pending = iter(items)
    failure = None

    async def worker():
        nonlocal failure
        while failure is None:
            item = next(pending, None)
            if item is None:
                return
            try:
                await process(item)
            except asyncio.CancelledError as error:
                if failure is None:
                    failure = error
                raise
            except Exception as error:
                # Stop admitting work. Let active documents finish journalling before releasing the run lock.
                if failure is None:
                    failure = error

    async with asyncio.TaskGroup() as group:
        for _ in range(min(DOCUMENT_WORKERS, len(items))):
            group.create_task(worker())
    if failure is not None:
        raise failure


async def acquire_requests(repo, project, requests, process, *, transport=None, guard=None, source_ref=None):
    """One admission per download window, independent receipts after each await."""
    from .admission import authorize_queued, start
    from .completion import finish
    from .receipts import ReceiptBatch
    from .service import acquire_locked
    from .store import AcquisitionStore, lock_sources

    local_slot = asyncio.Lock()
    sources = repo.for_purpose("generation") if source_ref is not None else None

    async def window(group):
        receipts = ReceiptBatch(repo, project, shared=len(group) > 1)
        jobs = [(AcquisitionStore(repo, project, r.operation_id, receipts=receipts), r) for r in group]
        admissions = start(repo, project, jobs)
        results = {}

        async def download(index):
            store, request = jobs[index]
            profile, saved = admissions[index]
            # Only the three active workers retain the original and extracted text.
            jobs[index] = admissions[index] = None
            if guard is not None:
                guard()
            page = transport(request.url) if transport else None
            if index >= DOCUMENT_WORKERS and saved is None:
                authorize_queued(store, request, source_ref=source_ref)
            else:
                # The connector already authorized its delivered text. A native
                # fetch needs the report again before disclosing the URL.
                if source_ref is not None and page is None:
                    sources.authorize_runtime(project, source_ref)
                if index >= DOCUMENT_WORKERS:
                    saved = store.get("result")
            results[request.operation_id] = await acquire_locked(
                store, request, profile, saved, local_slot=local_slot, fetcher=page, extractors=page
            )

        await _run(range(len(group)), download)
        committed = finish(repo, project, results)
        for request in group:
            process(request.url, committed[request.operation_id])

    for group in batched(requests, ADMISSION_WINDOW):
        with lock_sources(repo, project, [r.operation_id for r in group]):
            await window(group)
