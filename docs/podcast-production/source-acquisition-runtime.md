# Acquiring and extracting a source

`podgen.sources.acquisition.service.acquire_source` takes an `AcquisitionRequest` and returns an `AcquisitionResult`. It fetches the document behind a reported URL, records the bytes and produces a readable representation where possible. An exact citation requires a separate reading of that representation.

## Profile and rights

Use a production repository for the project and existing `Policy` references for storage and publication. The example assumes the project, repository, producer and policy references are already available.

```python
from uuid import uuid4
from podgen.domain.contracts.common import CodeProducer
from podgen.domain.contracts.evidence import SourceRights
from podgen.domain.acquisition import (
    VERSION, AcquisitionProfile, AcquisitionRequest,
)
from podgen.sources.acquisition.service import acquire_source

operation = uuid4()
producer = CodeProducer(
    kind="code", component="source-acquisition-setup",
    build_id=VERSION, operation_id=operation,
)
profile = repo.create(
    project_id, "ProcessingProfile",
    dict(
        profile_kind="extraction", implementation=VERSION, version="1",
        configuration=AcquisitionProfile().model_dump(mode="json"),
        input_profile_refs=[],
    ),
    producer=producer, operation_id=operation,
)
rights = SourceRights(
    access_class="project",
    storage_policy_ref=storage_policy_ref,
    publication_policy_ref=publication_policy_ref,
)
request = AcquisitionRequest(
    operation_id=uuid4(), source_id=uuid4(), url=reported_url,
    profile_ref=profile.ref, rights=rights, language="und",
)
result = await acquire_source(repo, project_id, request)
```

Retry with the same request, including its operation ID. The runtime reuses the saved original and extractor output. A changed request with a reused ID is rejected. Concurrent acquisition of the same operation returns `source_acquisition_busy`. Fetching a new version of a URL requires a new operation.

## HTTP transfer and recovery

New operations store `source-acquisition-request/2`. A reconstructed request without an explicit version uses the original operation's stored version. An explicit version mismatch conflicts. Existing `/1` requests retain the single profile deadline and prior fallback rules.

For `/2`, the initial HTTP request including redirects has up to 12 seconds to obtain response headers. Each nonempty chunk resets a 15-second idle timer. A shorter profile timeout limits both waits. The body has a separate five-minute ceiling that includes any range continuation. Byte limits apply to the declared size, received bytes and decoded content.

An interrupted 200 response with a known length and a nonempty prefix can continue once within the same operation. The client checks dispatch again and sends `Range` and `If-Range` to the final URL. It requires a strong ETag or, in the absence of an ETag, a Last-Modified date at least 60 seconds older than the response Date. The 206 response must match the validator, byte range, total length and content encoding. The original receipt records the continuation offset. Partial bytes stay in memory and do not survive process termination. They cannot be published or extracted on their own.

A size violation, timeout or incomplete transfer of the original stops browser and Jina retries for that URL. A distinct MediaWiki endpoint remains eligible. The browser can still render a challenge page. See `backend/tests/test_source_transfer.py`.

## What gets saved

The original HTTP body and acquisition record are saved first. The record captures requested and final URLs, redirect chain, response headers, status and acquisition time. Streaming limits bound the response and its decompressed body. Connections use a validated destination IP and ignore environment proxies. Cross-origin redirects drop credentials.

`SourceRevision` points to those exact bytes. The extractor receives the original directly or reads it from object storage on recovery. Its pinned `ProcessingProfile` records the extractor, version and configuration hash. The full extractor output is retained. Paragraph offsets address that text. DOM or PDF locations require an actual anchor from the extractor.

`AcquisitionStore.publication` publishes the original revision and checkpoint atomically. A second short transaction publishes metadata, the extractor profile, representation and outcome. Extracted text survives rollback of that transaction, allowing retry without a second fetch or extraction. Legacy checkpoints are still readable. The underlying `archive_write` transaction uses repeatable read, a project fence and a shared membership lock. A serialization retry repeats only the rolled-back SQL work. Byte processing stays outside the transaction.

The artifact writer batches distinct dependency references and verifies subtype, lineage, current access, withdrawal and publication policy. Replaying an immutable revision leaves its links intact. Blob and selector checks are prepared outside SQL. A byte descriptor establishes content identity. Authorization is checked again at publication. [Blob publication](blob-publication.md)

Empty or whitespace-only extractor output is an extraction failure. The original bytes and failure outcome are retained without publishing an empty text blob or representation. Configured fallbacks still run; a terminal unavailable source does not abort the corpus.

All new original and extracted-byte receipts check publication rights inside the locked receipt transaction. Bytes whose SHA is private to the technical archive are never included in project-visible receipts or representations. An unpublishable original becomes a durable failed-fetch outcome without body/SHA references; unpublishable derived text becomes an extraction-failure outcome retaining its accessible original. Both allow configured fallbacks and reuse their saved outcomes on retry. Project membership loss, byte revocation and inaccessible retained inputs remain fatal. No private-byte protection is removed.

MediaWiki responses, Jina responses, discovered PDFs and browser captures each have their own acquisition record and bytes. The result distinguishes technical availability, an unconfirmed document and a failed extraction. Check diagnostics for login or consent pages, challenges, publisher shells and error responses. A successful read can still describe an incomplete or factually incorrect document.

## Re-extracting a saved revision

```python
from podgen.domain.acquisition import ReExtractionRequest
from podgen.sources.acquisition.reprocess import reprocess_source

result = await reprocess_source(
    repo, project_id,
    ReExtractionRequest(
        operation_id=uuid4(),
        source_revision_ref=saved_source_revision_ref,
        profile_ref=profile.ref,
        reason="Install the missing local extractor",
    ),
)
```

`reprocess_source` uses the original named by the revision and the current access decision. It records the new result alongside the earlier failure. Repeating the same re-extraction operation reuses its result.

## Hosted worker network policy

Apply [the hosted deployment controls](hosted-deployment.md) before allowing paid jobs. The topic is text. Research can turn links in reports, citations and follow-up answers into source requests. A writing tool can also request a new URL directly. Treat every URL, DNS answer, redirect and document as untrusted.

The operator export disables browser fallback in the hosted copy of each acquisition profile and computes new profile keys and a new pack fingerprint. Existing local profiles keep their settings. Re-export and review any old pack that enabled the browser or omitted the flag. Such profiles fail hosted pack validation, episode pricing, credit reservation and source loading. The worker also checks the pinned profile alongside model credentials before executing an earlier queued run or resume. Deploy the hosted worker without Chromium or Playwright.

Hosted source requests use HTTP on port 80 or HTTPS on 443. Single-label names, credentials, scoped addresses and nonpublic destinations are rejected. Each native connection resolves the destination, checks all returned addresses and connects directly to a checked IP. Every new native request, redirect and range retry checks the current Procrastinate delivery, episode state and spend grant. A response already in flight may finish. Future requests require a fresh check.

Exa discovery checks each URL and authorizes DNS in groups of up to five distinct hosts. Google citation redirects have their own access check and destination lookup. Replaying a captured Contents response requires no DNS or new POST. Before sending a previously planned but unsent batch, the worker rechecks the destinations. If any are disallowed, it leaves the saved request intact and uses guarded native acquisition for the batch.

**Network isolation is required.** Enforce a default-deny outbound policy for the worker at the network boundary. Allow DNS only through the approved resolver, narrow private routes for the database and object store, and the necessary public web and provider traffic. Block access from source retrieval to internal and administrative services, host and cloud metadata, and private or special-use ranges over both IPv4 and IPv6. Include services with public addresses and routes that translate public destinations into private ones. Verify the effective routes and firewall rules for the deployed network. The application cannot infer these from global IP classification. A transparent egress gateway can enforce this separation. The source client ignores environment proxy settings. See the [OWASP SSRF prevention guidance](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html).

## Dependencies and fallback paths

- The core environment includes Trafilatura, pypdfium2 and PyPDF2. In `marker_with_text_fallback` mode a time-limited Marker worker runs before text-layer fallback. `text_layer_only` skips OCR. A missing worker, timeout or empty extraction is visible in diagnostics.
- The server launches the packaged OCR script in isolated mode. The worker environment installs only OCR dependencies because Surya and the server require different major versions of pypdfium2. Install it with `uv sync --project backend/ocr --python 3.13`, provision the model weights and set `marker_python_executable` to the absolute path of that environment's Python. The worker project pins Marker 1.5.5, Surya 0.12.1 and transformers 4.57.6 on Python 3.12–3.13. Run the [worker compatibility tests](../../backend/ocr/tests/test_marker_compat.py) with `uv run --project backend/ocr pytest backend/ocr/tests`.
- Local acquisition profiles default to the Chromium fallback. Install the backend's `browser` extra and Chromium (`uv run --project backend --extra browser playwright install chromium`) to make the local worker available. The browser guard checks navigation and subrequests, limits network requests to the selected hostname, blocks service workers and limits the stored result. A rendered capture is a separately identified representation of the page.
- Jina is opt-in via `enable_jina` and reads its key from `jina_credential_env` (default `JINA_API_KEY`). When it points to a PDF, Podgen records that subsequent fetch as a separate original. The acquisition profile pinned in a historical run determines which routes were available there.
