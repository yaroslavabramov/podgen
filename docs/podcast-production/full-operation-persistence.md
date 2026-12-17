# Full-operation persistence boundaries

Each user action has one owner. A wakeup, a permission check and an archive
read do not themselves justify running the parent operation. Use the following
boundaries to audit the [hosted journey](../../evals/reports/hosted.md#cost-of-one-hosted-order).

| Action | Authority and lifetime | Allowed work and failure boundary |
| --- | --- | --- |
| Sign in and browse | Current session and workspace grant per HTTP request | Read the requested page and active command. No workspace provisioning on a repeat read. |
| Order and retry | Show revision, preset, actor and request hash | Persist the checked command once. Owners and editors can generate. Viewers can read. |
| Take work | Procrastinate delivery and worker ID | Validate current membership, original consent and operator limits. No authorization survives an external wait. |
| Submit research | Immutable approved commission and one provider job | Preserve intent before sending. Recover a known job by ID. Never resubmit an unknown outcome. |
| Observe research | Provider job, active delivery and next wake time | One status GET. Preserve the response. While pending, release capacity with the same production revision. Advance once on completion. A failed reply must not replace the last valid job. |
| Extend the evidence | Pending tool request, ordered admissions and child result | Process the new answer once, preserve its source bindings and continue the interrupted turn. Do not restart completed model work. |
| Generate and review | Frozen run inputs, stage cursor and exact receipts | Check current rights before each action. Count a bound request once. Reuse the committed request and results in the active operation. Reopen archives on recovery. |
| Render, verify, repair | Accepted script, utterance and master identities | Reuse completed parts and charge only new work. Capture partial responses. Publish no incomplete master. |
| Accept and play | Current master, checksums and live resource dependencies | Acceptance must not re-render. Resolve the named revision, verify the requested blocks and reauthorize after I/O. No reconstruction of the editorial process. |
| Interrupt and reconcile | Original delivery and worker ID, grant revision and provider receipts | Record late receipts, refuse stale publication, block uncertain requests and recover explicit retries from the last committed boundary. |

The same controls apply to preview recording and publication. Separate fixture
preparation, external calls, metadata, stored bytes and delivery in measurements.
The cost of a repeated action matters even when it does not grow with history.

## Passing work between stages

One invocation can retain up to 4,096 immutable runtime records, 32,768 typed
references and 2 MiB of serialized output. Only ordinary inserts committed by
this invocation contribute bodies. A read checks current membership, purpose,
provenance and withdrawals before returning a fresh copy. Eviction and restart
both fall back to the same durable record. Rollback discards pending outputs.

For a hosted model call, the journal writes the intent and checks its delivery,
episode, grant and applicable request limit in one statement. Only a new,
committed intent authorizes dispatch. A received count survives rejection of
the next submission. Recording a response remains possible after a pause.

Recognition saves the exact request before dispatch and the response before
local processing. The worker passes these bytes directly to the next step.
A restart reads the saved response. Recognition, candidate evidence and the
processing outcome commit together.

## Document acquisition and publication

An acquisition operation owns its received original, extraction and publication.
A complete research corpus runs up to three independent document acquisitions
at once. The corpus shares one slot for browser work and extraction, including
OCR. A worker checks the dispatch guard after acquiring the slot. Each canonical
URL keeps its operation ID and each reported URL keeps its original position and
citations. On a document exception, active workers finish their documents before
the corpus lock is released. A retry resumes the saved document operations. The
final corpus is published after every document has an outcome.

Before a native download, the worker verifies access to the report that
supplied the URL. A queued download rechecks the report and acquisition
policy in one fresh snapshot. When a connector has already returned the
text, the connector checks the report and receipt together at handoff.

The original HTTP response becomes durable before extraction starts. A received
body and its verified content descriptor can be passed to the next local stage;
recovery loads the archived body instead of fetching it again.

Artifact publication prepares and verifies bytes before opening its SQL transaction.
Within the short transaction, it authorizes the unique dependency set and checks
every field-specific binding. Deduplicating reads must not collapse different
lineage, subtype or public/evaluator requirements on the same reference. A complete
document transition publishes its artifacts and checkpoint together. Failed
transactions expose neither half a representation nor a completed acquisition.
The composite acquisition owner uses the existing `archive_write` callback:
repeatable read, project fence and membership lock, with retries limited to
rolled-back SQL. Prepared bytes remain outside; descriptors escape only after commit.

Prepared bytes certify content and storage ownership, not access. Permissions and
withdrawals are checked again at publication. No SQL snapshot crosses provider or
remote storage I/O. The common package importer follows the same byte/publication
boundary; it is not a separate writer.

## Initial retrieval preparation

The writing operation prepares its execution inputs and binds lazy source text
before constructing retrieval. Index access uses that prepared input identity from
its first batch, with fresh authorization on each inference/write boundary.

Each existing bounded passage batch uses one multirow insert. Its completion cursor
advances in the same transaction. A failed insertion leaves both rows and cursor
unchanged. Reusable document identities, vectors, source coordinates, ranking and
run-specific source labels retain their existing contracts.

## Accepted planning selections

The accepted clearance owns a versioned immutable supplemental-selection result,
including an explicit empty selection. Its identity binds the exact clearance,
candidate plan and accepting review. Planning history is inspected once when that
result is published. A legacy clearance is adopted once without rewriting its
record or model request.

Stage preparation reads these selections; it does not replay tool history to
rediscover them. Continuations retain their parent run provenance and exact plan
hashes. Only the chosen plan's selected reports enter the author payload. Stored
event identities support audit; they do not manufacture generic runtime references
to private execution aliases.

## Accepted script validation and audio

Full structural validation belongs to editorial acceptance. A versioned immutable
proof binds the manifest, outcome, final script and final reviews. Ordinary reads
authorize those exact inputs and check their bindings. They do not replay all
revision and review logic. A stored outcome without a matching proof fails closed.
Reading it cannot certify it or authorize another generation. Full replay remains an explicit audit operation.

One locked audio operation owns its immutable attempt/result/accounting descriptors.
Successful steps return them to render and accounting directly. Recovery reads the
existing journal in bounded batches; no additional audio state machine is added.
An uncertain submit never permits automatic resend. If a write acknowledgement is
lost, in-memory state cannot be treated as authoritative for another step.

The mastering operation converts the assembled PCM into a mono playback source,
measures it, chooses the gain against the configured loudness and headroom, then
renders the final master. Full decoding of the delivered master supplies both
the final measurements and the normalization check. The decoder counts frames
and full-scale samples in blocks of 65,536 frames.

## Qualification

Use a fresh pre-episode database snapshot, all retained source fetch/extraction
responses, the complete model/count trace, and all paid audio receipts. Run actual
acquisition, index preparation, tools, persistence, assembly and export with network
dispatch forbidden. Compare native requests, final script identity and master WAV
bytes. Repeat the completed operation to verify no new external work.

Measure each phase, SQL call sites, object I/O, elapsed time and peak memory on both
the baseline and candidate. Include first-use index construction. Retain failures
and recovery tests separately; do not compare an uninterrupted offline run directly
with a historical run containing provider waits and manual recovery gaps.

A historical replay of the hieroglyphs episode used the same pre-episode database, 54 archived source fetches and extractions, 84 model responses, 84 token counts, 28 research exchanges and two speech responses on each version. It ran local retrieval, FFmpeg, assembly and export with external dispatch disabled. Against baseline `b2e07b16`, client SQL fell from 61,312 to 37,518 and measured phase time from 572.90 to 537.39 seconds. The auxiliary cold outcome read cost 29 statements, compared with a prior measurement of 1,219. The runs reproduced script and master audio. The SQL counts exclude server-side trigger work and the timings represent one local run per version.
