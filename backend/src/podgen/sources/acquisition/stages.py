"""Durable per-document fetch and extraction stages."""

import asyncio
from contextlib import nullcontext

import httpx

from podgen.domain.acquisition import AcquiredSource
from podgen.domain.contracts.common import BlobRef
from podgen.domain.dispatch import before_external, is_hosted
from podgen.domain.errors import ContractError
from podgen.persistence.artifact_preparation import verified_bytes
from podgen.persistence.publication_plan import PublicationBatch
from podgen.sources.extraction.contracts import ExtractedDocument

from .network import _check_ssrf
from .persistence import load_original, save_original
from .receipts import RestrictedSourceBytes
from .representation import save_representation
from .transfer import ByteLimitExceeded, IncompleteTransfer


async def acquire_document(
    store, request, profile, role, url, fetcher, extractors, *, headers=None, local_slot=None
):
    key = role + ":outcome"
    records = store.stages(role, ("outcome", "original", "source", "extracted", "representation"))
    saved = records[key]
    if saved is not None:
        store.outcomes[role] = saved
        return AcquiredSource.model_validate(saved["source"]) if saved["source"] else None
    original = load_original(store, role, records[role + ":original"])
    if original is None:
        async with local_slot if local_slot is not None and role == "browser" else nullcontext():
            before_external("source_fetch", f"{request.operation_id}:{role}")
            try:
                if role == "jina" and is_hosted():
                    # The reader receives the original URL inside its own request path.
                    await asyncio.to_thread(_check_ssrf, request.url)
                document = await fetcher.fetch(url, profile, headers=headers)
            except (ValueError, RuntimeError, OSError, TimeoutError, ImportError, httpx.HTTPError) as error:
                return unavailable_document(store, role, error)
        try:
            original = await save_original(store, request, role, document)
        except RestrictedSourceBytes as error:
            return unavailable_document(store, role, error)
    from podgen.domain.contracts.common import ArtifactRef

    prior = records[role + ":source"]
    source = (
        store.repo.get(store.project, ArtifactRef.model_validate(prior["source_revision_ref"]))
        if prior
        else None
    )
    return await extract_document(
        store,
        request,
        profile,
        role,
        original.document,
        source,
        extractors,
        acquisition_ref=store.ref(role + ":original"),
        records=records,
        original_proof=original.verified,
        local_slot=local_slot,
    )


async def extract_document(
    store,
    request,
    profile,
    role,
    document,
    source,
    extractors,
    *,
    acquisition_ref,
    records=None,
    original_proof=None,
    local_slot=None,
):
    key = role + ":outcome"
    if records is None:
        records = store.get_many(
            [role + ":" + suffix for suffix in ("outcome", "extracted", "representation")]
        )
    saved = records[key]
    if saved is not None:
        store.outcomes[role] = saved
        return AcquiredSource.model_validate(saved["source"])
    extracted_record = records[role + ":extracted"]
    if extracted_record is None:
        async with local_slot if local_slot is not None else nullcontext():
            before_external("source_extract", f"{request.operation_id}:{role}")
            try:
                extracted = await extractors.extract(document, profile, role=role)
                if not extracted.text.strip():
                    raise ValueError("source_extraction_empty")
            except ContractError:
                raise
            except (ValueError, RuntimeError, OSError, TimeoutError, ImportError) as error:
                return extraction_failure(
                    store,
                    request,
                    role,
                    source,
                    document,
                    profile,
                    original_proof,
                    acquisition_ref,
                    error,
                )
        extracted_record = dict(metadata={k: v for k, v in extracted.__dict__.items() if k != "text"})

        def receipt(blob):
            extracted_record.update(
                text_blob=blob.model_dump(mode="json"),
                original_ref=acquisition_ref.model_dump(mode="json"),
                request_ref=store.ref("request").model_dump(mode="json"),
            )
            return extracted_record

        try:
            await store.receipt(
                role + ":extracted",
                extracted.text.encode("utf-8"),
                "text/plain; charset=utf-8",
                receipt,
            )
        except RestrictedSourceBytes as error:
            return extraction_failure(
                store,
                request,
                role,
                source,
                document,
                profile,
                original_proof,
                acquisition_ref,
                error,
            )
    else:
        extracted = ExtractedDocument(
            text=store.bytes(
                role + ":extracted", BlobRef.model_validate(extracted_record["text_blob"])
            ).decode("utf-8"),
            **extracted_record["metadata"],
        )
    store.texts[role] = extracted.text
    text_blob = BlobRef.model_validate(extracted_record["text_blob"])
    text_proof = verified_bytes(store.repo, store.project, text_blob, extracted.text.encode("utf-8"))
    represented = save_representation(
        store,
        request,
        role,
        source,
        document,
        extracted,
        profile,
        text_proof,
        original_proof,
        acquisition_ref,
        records[role + ":representation"],
    )
    return _outcome(store, role, represented)


def saved_extracted_text(store, source):
    ref = source.representation_refs[0]
    payload = store.repo.get(store.project, ref).payload
    blob = BlobRef.model_validate(payload["canonical_text_blob"])
    return store.repo.read_blob(store.project, ref, blob).decode("utf-8")


def extraction_failure(
    store, request, role, source, document, profile, original_proof, acquisition_ref, error
):
    from .representation import publish_document

    value = publish_document(
        store,
        request,
        role,
        source,
        document,
        None,
        profile,
        None,
        original_proof,
        acquisition_ref,
        "extraction_failed",
        [type(error).__name__ + ":" + str(error)],
        transfer_failure="size_limit" if isinstance(error, ByteLimitExceeded) else None,
    )
    return _outcome(store, role, value)


def _outcome(store, role, value):
    if isinstance(value, PublicationBatch):
        return value
    store.outcomes[role] = value
    return AcquiredSource.model_validate(value["source"])


def unavailable_document(store, role, error):
    value = dict(source=None, diagnostics=[type(error).__name__ + ":" + str(error)])
    if isinstance(error, ByteLimitExceeded):
        value["transfer_failure"] = "size_limit"
    elif isinstance(error, (TimeoutError, httpx.TimeoutException)):
        value["transfer_failure"] = "timeout"
    elif isinstance(error, IncompleteTransfer):
        value["transfer_failure"] = "incomplete"
    store.put(role + ":outcome", value)
    store.outcomes[role] = value
    return None
