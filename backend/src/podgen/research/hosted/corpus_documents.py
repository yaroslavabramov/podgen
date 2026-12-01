"""Acquire independent documents under their existing durable operation IDs."""

import asyncio
from functools import partial
from uuid import uuid5

from podgen.domain.canonical import digest
from podgen.sources.acquisition.contracts import AcquisitionRequest, AcquisitionResult
from podgen.sources.acquisition.service import acquire_source

# Each active acquisition can hold a database lock connection and an extractor.
DOCUMENT_WORKERS = 3


async def _acquire_one(journal, operation_id, config, root, url, valid, reusable, acquire):
    key = root + ":document:" + digest(url)
    saved = journal.get(key)
    if saved is not None:
        return saved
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
    if acquire is acquire_source:
        acquire = partial(acquire_source, local_slot=asyncio.Lock())
    pending = iter(documents.items())
    outcomes = {}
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
                    journal, operation_id, config, root, url, valid, reusable, acquire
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
