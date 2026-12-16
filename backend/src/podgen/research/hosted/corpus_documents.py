"""Acquire independent documents under their existing durable operation IDs."""

from uuid import uuid5

from podgen.domain.acquisition import AcquisitionRequest, AcquisitionResult
from podgen.domain.canonical import digest
from podgen.persistence.acquisition_contracts import JournalBinding
from podgen.sources.acquisition.batch import DOCUMENT_WORKERS as DOCUMENT_WORKERS
from podgen.sources.acquisition.batch import download_documents


def _request(journal, operation_id, config, url):
    return AcquisitionRequest(
        operation_id=uuid5(operation_id, url),
        source_id=uuid5(journal.project, "reported-source:" + url),
        url=url,
        profile_ref=config.profile_ref,
        rights=config.rights,
    )


async def acquire_documents(journal, operation_id, config, root, documents, reusable, acquire):
    keys = {url: root + ":document:" + digest(url) for url in documents}
    # Historical runs and injected acquirers keep their corpus-level receipts.
    # The caller holds the corpus lock through admission and final publication.
    saved = journal.get_many(keys.values())
    outcomes = {url: saved[key] for url, key in keys.items() if key in saved}

    requests = {}
    for url, valid in documents.items():
        if url in outcomes:
            continue
        if url in reusable:
            outcomes[url] = reusable[url]
        elif not valid:
            outcomes[url] = AcquisitionResult(
                acquisition_record_ref=journal.put(keys[url] + ":request", dict(reported_url=url)),
                sources=[],
                status="failed",
                diagnostics=["invalid_reported_source_url"],
            ).model_dump(mode="json")
        else:
            requests[url] = _request(journal, operation_id, config, url)
            continue
        journal.put(keys[url], outcomes[url])

    def completed(url, result):
        outcomes[url] = result.model_dump(mode="json")
        expected = JournalBinding(requests[url].operation_id, "request").reference()
        if result.acquisition_record_ref != expected:
            journal.put(keys[url], outcomes[url])

    await download_documents(journal.repo, journal.project, requests, acquire, completed)
    return outcomes
