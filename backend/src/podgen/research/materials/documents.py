"""Download independent URLs concurrently, then assign run-local IDs in request order."""

import asyncio
from uuid import uuid5

from podgen.domain.canonical import digest
from podgen.research.hosted.corpus_acquisition import canonical_url
from podgen.sources.acquisition.batch import run_batch
from podgen.sources.acquisition.contracts import AcquisitionRequest
from podgen.sources.material_requests import MaterialResolution

from .admissions import DocumentAdmissions

TEMPORARY_RETRIES = 2
TEMPORARY = {"http_status_429", "http_status_503", "maintenance_page"}


def temporary(outcome):
    """Rate limiting and maintenance refuse now, not the document itself."""
    if outcome["status"] == "available" or not outcome["sources"]:
        return False
    return any(TEMPORARY & set(source["diagnostics"]) for source in outcome["sources"])


def attempt_keys(store, config, urls):
    """Read one checkpoint batch per retry depth. A new request may retry a temporary refusal."""
    keys = {
        url: "material-document:"
        + digest(
            dict(
                url=url,
                profile=config.profile_ref.model_dump(mode="json"),
                rights=config.rights.model_dump(mode="json"),
            )
        )
        for url in urls
    }
    pending = keys.copy()
    outcomes = {}
    for attempt in range(TEMPORARY_RETRIES + 1):
        if not pending:
            break
        saved = store.get_many(pending.values())
        retry = {}
        for url, key in pending.items():
            if key not in saved:
                keys[url] = key
            elif attempt < TEMPORARY_RETRIES and temporary(saved[key]):
                retry[url] = f"{key}:retry:{attempt + 1}"
            else:
                outcomes[url] = saved[key]
        pending = retry
    return keys, outcomes


def download(resolver, store, urls, guard):
    keys, outcomes = attempt_keys(store, resolver.config, urls)

    async def process(url, acquire):
        guard()
        key = keys[url]
        request = AcquisitionRequest(
            operation_id=uuid5(store.run_id, key),
            source_id=uuid5(store.project, "reported-source:" + url),
            url=url,
            profile_ref=resolver.config.profile_ref,
            rights=resolver.config.rights,
        )
        result = await acquire(store.repo, store.project, request)
        outcomes[url] = result.model_dump(mode="json")
        store.put(key, outcomes[url])

    missing = [url for url in keys if url not in outcomes]
    if missing:
        asyncio.run(run_batch(missing, resolver.acquire, process))
    return keys, outcomes


def packet_sources(resolver):
    known = {}
    for source in resolver.materials.packet.sources:
        if not source.document:
            continue
        value = MaterialResolution(
            dict(
                status="resolved",
                source_id=source.source_id,
                title=source.title,
                availability=source.status,
                reused=True,
            )
        )
        for url in (source.reported_url, source.resolved_url if resolver.report_delivery else None):
            if key := canonical_url(url):
                known.setdefault(key, value)
    return known


def resolve_documents(resolver, store, urls, guard):
    """The caller holds the writing run lock until ordered admission finishes."""
    guard()
    ordered = [canonical_url(url) for url in urls]
    results = packet_sources(resolver)
    results[None] = MaterialResolution(dict(error="invalid_source_url"))
    pending = list(dict.fromkeys(url for url in ordered if url not in results))
    if pending:
        admissions = DocumentAdmissions(store, resolver.materials, aliases=resolver.report_delivery)
        keys, outcomes = download(resolver, store, [u for u in pending if u not in admissions.known], guard)
        guard()
        loaded = admissions.load(pending)
        for url in pending:
            guard()
            ref = admissions.known.get(url)
            if ref is not None:
                admission = loaded[ref]
                results[url] = reused(admission)
            else:
                result = publish(store, admissions, url, keys[url], outcomes[url])
                results[url] = result
                if result.admissions:
                    loaded[admissions.known[url]] = result.admissions[0]
    return [results[url] for url in ordered]


def publish(store, admissions, url, key, outcome):
    admission = admissions.admit(url, outcome)
    if admission is None:
        return MaterialResolution(
            dict(
                status="unavailable",
                url=url,
                attempt_ref=store.ref(key).model_dump(mode="json"),
                diagnostics=outcome["diagnostics"],
                representations=outcome["sources"],
            )
        )
    return MaterialResolution(
        dict(
            status="resolved",
            source_id=admission.source_id,
            title=admission.title,
            availability=admission.catalog["status"],
            admission_ref=admission.catalog["admission_ref"],
        ),
        (admission,),
    )


def reused(admission):
    return MaterialResolution(
        dict(status="resolved", source_id=admission.source_id, title=admission.title, reused=True),
        (admission,),
    )
