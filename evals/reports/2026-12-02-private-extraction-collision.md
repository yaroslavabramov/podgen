# Nonempty extracted text matching private archive bytes

The previous empty-text fix was too narrow. After continuing acquisition, document 46 returned an HTTP 200 HTML shell instead of its requested PDF. Local extraction yielded the six bytes `DSpace`, whose SHA was already protected by the project's private technical archive. Publishing its public extraction receipt raised `reference_unavailable` again. Hosted research was not repeated.

## Ownership and invariants

`AcquisitionStore.receipt` still owns staged bytes and the atomic receipt publication. For newly extracted text only, `text_publication.require_public_text` runs in the existing project-locked publication transaction after fresh write authorization. Private-only output produces a typed `RestrictedExtraction`; the extraction stage publishes the existing failure outcome, with no text checkpoint, representation, text excerpt or protected SHA in its diagnostic. The original stays retained and configured fallbacks remain eligible. Failed extraction and private text share the same failure-publication path.

The system does not catch generic `AccessDenied`. Missing membership, revoked bytes and inaccessible retained inputs still fail. The generic blob writer, privacy rules, old receipts, operation IDs, model requests and provider behavior are unchanged. Failed publication rolls back its SQL; replay of a completed outcome performs no extraction or fetch. No process cache or history scan was added.

## Verification

- Acquisition, corpus, reference-contract, empty-text and private-text tests: 48 passed; expanded empty/private-text corpus regression: 5 passed (49 distinct tests across this scope).
- Private shell and substantive private text produce no public text and can use browser fallback. The same bytes remain prohibited in public runtime records.
- Membership lost after extraction and revoked output remain fatal, without a terminal source result or failure outcome.
- Corpus admission completes with an unreadable empty/private source alongside a readable source. Replaying the operation repeats no fetches. Existing concurrency, original/output recovery and changed-request tests pass.
- Ruff and diff checks pass.
- Replayed actual saved document 46 with network forbidden: the previous error is reproduced by the old code; the fix retains its extraction-failure outcome. Only this local unpaid recovery stage was executed. The episode was not resumed and no research/provider calls were issued.

## Measurements

Full exports and measurement scripts are in `tmp/empty-source-fix/`. A complete native acquisition was measured using a fresh test project and synthetic fetch responses: a private `DSpace` output followed by a readable browser fallback. Setup is excluded. Each first run uses a fresh process; replay runs in that process. Object byte totals instrument FileObjectStore reads and new publications, excluding temporary staging-file traffic.

| Native acquisition | SQL | Fetch responses | Provider calls | Bytes read | Bytes published | Time | Traced peak |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline, aborts before fallback | 34 | 1 | 0 | 38 | 32 | 0.826s | 34,109,159B |
| Fixed, fallback completes | 102 | 2 | 0 | 3,068 | 3,062 | 0.864s | 34,271,051B |
| Fixed replay | 13 | 0 | 0 | 0 | 0 | 0.032s | 160,953B |

The fixed complete operation performs additional work because it retains the failed source, acquires the fallback, and publishes its full representation and result. The text publication check adds one bounded SHA-policy query per new text receipt, within existing operation publication, independent of document/history count.

Actual document 46, initialization plus original stage: baseline 21 SQL / 0.871s / 34,614,189B peak, fixed 39 SQL / 0.875s / 34,617,954B peak, replay 14 SQL / 0.067s / 726,963B peak. Original size is 724 bytes. No network was allowed. The fixed stage publishes zero text representations.

Unverified: remaining remote corpus documents, real browser fallback for document 46, and downstream writing/audio for this episode. These measurements do not establish full episode completion. Original-byte authorization failures remain fatal by design; this change narrowly handles newly derived, unpublishable text without making protected bytes public.
