"""Acquire independent documents under their existing durable operation IDs."""

from uuid import uuid5

from podgen.domain.acquisition import AcquisitionRequest, AcquisitionResult
from podgen.domain.canonical import digest
from podgen.persistence.acquisition_contracts import JournalBinding
from podgen.sources.acquisition.batch import DOCUMENT_WORKERS as DOCUMENT_WORKERS
from podgen.sources.acquisition.batch import run_batch


async def _acquire_one(journal, operation_id, config, key, url, valid, reusable, acquire):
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
            if result.acquisition_record_ref == JournalBinding(request.operation_id, "request").reference():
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
    keys = {url: root + ":document:" + digest(url) for url in documents}
    # Historical runs and injected acquirers keep their corpus-level receipts.
    # The caller holds the corpus lock through admission and final publication.
    saved = journal.get_many(keys.values())
    outcomes = {url: saved[key] for url, key in keys.items() if key in saved}

    async def process(url, acquire):
        outcomes[url] = await _acquire_one(
            journal, operation_id, config, keys[url], url, documents[url], reusable, acquire
        )

    pending = []
    for url, valid in documents.items():
        if url in outcomes:
            continue
        if not valid or url in reusable:
            await process(url, acquire)
        else:
            pending.append(url)
    if pending:
        await run_batch(pending, acquire, process)
    return outcomes
