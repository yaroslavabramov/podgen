"""Acquire independent documents under their existing durable operation IDs."""

import asyncio
from functools import partial
from uuid import uuid5

from podgen.domain.canonical import digest
from podgen.sources.acquisition.contracts import AcquisitionRequest, AcquisitionResult
from podgen.sources.acquisition.service import acquire_source

# Each active acquisition can hold a database lock connection and an extractor.
DOCUMENT_WORKERS = 3


async def _acquire_one(journal, operation_id, config, key, url, valid, reusable, acquire, native):
    outcome = reusable.get(url)
    if outcome is None:
        if valid:
            request = AcquisitionRequest(
                operation_id=uuid5(operation_id, url),
                source_id=uuid5(journal.project, "reported-source:" + url),
                url=url,
                profile_ref=config.profile_ref,
                rights=config.rights,
            )
            result = await acquire(journal.repo, journal.project, request)
            if native:
                # acquire_source commits its own terminal receipt before returning.
                # A retry enters that same operation and validates its request and result.
                return result.model_dump(mode="json")
        else:
            result = AcquisitionResult(
                acquisition_record_ref=journal.put(key + ":request", dict(reported_url=url)),
                sources=[],
                status="failed",
                diagnostics=["invalid_reported_source_url"],
            )
        outcome = result.model_dump(mode="json")
    journal.put(key, outcome)
    return outcome


async def acquire_documents(journal, operation_id, config, root, documents, reusable, acquire):
    native = acquire is acquire_source
    if native:
        acquire = partial(acquire_source, local_slot=asyncio.Lock())
    keys = {url: root + ":document:" + digest(url) for url in documents}
    # Historical runs and injected acquirers keep their corpus-level receipts.
    # The caller holds the corpus lock through admission and final publication.
    saved = journal.get_many(keys.values())
    outcomes = {url: saved[key] for url, key in keys.items() if key in saved}
    pending = iter((url, valid) for url, valid in documents.items() if url not in outcomes)
    failure = None

    async def worker():
        nonlocal failure
        while failure is None:
            item = next(pending, None)
            if item is None:
                return
            url, valid = item
            try:
                outcomes[url] = await _acquire_one(
                    journal, operation_id, config, keys[url], url, valid, reusable, acquire, native
                )
            except asyncio.CancelledError as error:
                if failure is None:
                    failure = error
                raise
            except Exception as error:
                # Stop admitting work. Let active documents finish journalling before releasing the run lock.
                if failure is None:
                    failure = error

    async with asyncio.TaskGroup() as group:
        for _ in range(min(DOCUMENT_WORKERS, len(documents))):
            group.create_task(worker())
    if failure is not None:
        raise failure
    return outcomes
