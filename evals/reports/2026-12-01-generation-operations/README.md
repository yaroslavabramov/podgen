# Generation operation refactoring

Status: operation changes qualified within the scopes below; whole-backend readiness is not established. No paid dispatch was used.

## Ownership and implementation

`docs/podcast-production/current-execution-state.md` defines the invariants before
implementation. The existing private journal remains the sole execution owner.
Migration 0036 atomically maintains disposable attempt/physical-step descriptors
and distinct input bindings with every immutable checkpoint. Readers no longer
fold state history. Historical entry denials, owned-byte revocations and every
contributing input generation remain freshly authorized. SQL/storage/provider
boundaries and exact provider-count receipts retain their existing contracts.

Journal manifest/attempt reads now share bounded metadata operations. Writing
admission reuses its already-loaded frozen manifest. Event metadata reads omit
semantic checkpoint data. These changes affect all writing stages through the
existing journal; no alternate coordinator or global permission cache is added.

Both retrieval adapters inline the permitted corpus so each branch reads its
required columns. Exact-copy grouping retains every alias and the existing sort
and cap semantics, using a hashable null-preserving digest equality. The digest
constraint reserves the empty string exclusively as a NULL join sentinel. Missing
fingerprints still cause an explicit error.

## Complete-path review

- Research: existing durable job heads and exchange records own polling/recovery.
- Acquisition: existing original/extraction receipts and atomic document batches own
  fetch/extraction reuse. This patch does not add another document writer.
- Index preparation: existing content/configuration identities own reusable vectors;
  memberships and authorization stay run-specific. New work targets search SQL.
- Writing/review: the journal now owns current descriptors, input bindings and facts
  in one transaction. Accounting and count receipts remain with their typed owners.
- Audio: existing descriptors own paid attempts, render results and assembly.
  Uncertain submission behavior is unchanged.
- Export/audit: bounded archive pagination intentionally retains historical folding
  for a frozen revision prefix. Current reads use the direct state projection.

## Qualification boundaries

The unmodified current HEAD, frozen under `tmp/generation-operation-audit-2026-12-01/baseline-code`,
failed the historical full replay before its first planner response. Its native
count request differs from the retained November request in instructions and
`parallel_tool_calls` (false versus true). The comparator was not weakened and
no retained answer was supplied to a mismatched request.

A historical comparison uses `f6a58495` (the documented successful replay version)
and a snapshot with only this patch's production changes applied. It qualifies
these operation changes against the retained native requests, script and audio;
it does not establish a complete current-HEAD replay with a new editorial release.
Raw requests, responses, profiles and logs stay under `tmp/`. Skipped genuine v1/v2
archive tests require separately restored private fixtures and must not be counted
as passing legacy qualification.

## Current-code qualification

An isolated source snapshot (`validation-code`) contains the proposed production
code and tests, with `evals/reports/` removed. PostgreSQL is disposable and migrated
from an empty database. The focused persistence/execution pass reached **169 passed,
8 skipped**, before stopping on five failures: the three legacy parent-bundle
fixtures, the historical migration-writer test and a release-preview profile stub.
A subsequent selected run passed **67 tests**, including complete solo/dialogue
production, source search and streaming, current descriptors, rollback, rebuilding
from immutable facts, fresh historical withdrawal, 4,096 extra observations and
an actual indexed lookup among 4,096 additional physical steps. Native private
journal core/runtime, authorization and retry/concurrency tests are included in
the first pass. The eight skipped cases require genuine restored v1/v2 fixtures.

The opt-in `backend/benchmarks/episode_operation_probe.py` measures the existing
complete current episode fixture on separate fresh before/after databases. It
runs normal acquisition, planning/revision/readings, writing, persistence, audio,
export and completed resume. The fixture provides explicit external-response
doubles; this is not a real-inference latency benchmark.

| Complete current fixture | Before | After |
| --- | ---: | ---: |
| Client SQL | 9,146 | 8,623 |
| Logical staged/published bytes | 2,967,700 / 2,967,700 | 2,967,700 / 2,967,700 |
| Logical store bytes read | 5,925,024 | 5,925,024 |
| Generation / exact count calls | 15 / 15 | 15 / 15 |
| Research / fetch / speech calls | 1 / 1 / 1 | 1 / 1 / 1 |
| Measured operation seconds | 9.507 | 8.829 |
| Process peak RSS bytes | 1,079,246,848 | 1,047,166,976 |

The master WAV SHA-256 is identical. Requests also match after normalizing the
fixture's transport UUIDs and opaque catalog/result versions. This normalized
synthetic comparison is separate from the exact retained-native-request oracle.
Object counters describe logical store operations, not remote network traffic;
process RSS includes imports/model initialization. Timings are one observation
per version, not a demonstrated stable speedup.

## Known defects and limits

The entire backend suite is **not green**. Two broad passes were interrupted to
inspect failures; they are not complete qualifications. Representative failures
were rerun on the unmodified frozen current HEAD:

- Local audio replacement reads a legacy assembly without `speaker_voices` and
  indexes a missing `parts` field (`audio/assembly/subject.py`).
- Generated SourceRevision/editorial schemas differ from checked-in schema files.
- Several release/continuation fixtures provide a profile without the now-required
  `data_retention_policy_ref`; one candidate prompt fixture points to removed files.
- A historical source-adapter hash is absent from its retained index.
- The old parent-bundle growth fixture publishes a generic reference to a private
  alias and correctly receives `AccessDenied` before reaching its measurement.
- The old migration test calls the latest writer on schema 0001, which lacks
  `reference_policy`, before upgrading. It needs a version-bound historical writer.

All eight selected schema/profile/history/growth/migration failure cases also fail
on the unmodified current HEAD (`baseline-defects.log`); the audio failure is in
`preexisting-audio-failure.log`. They are outside the operation refactoring and
are not hidden by changing authorization or regenerating archived instructions.
A dialogue failure during the interrupted broad run did not recur in the selected
run; no product-readiness claim is made from the interrupted run.

Still unverified: genuine private v1/v2 migrations/resume; large multi-user and
multi-project load; remote S3 traffic/latency; CPU scaling of the local inference
models across large corpora; complete current-release replay on real retained
provider responses (the available full tape belongs to the historical release).

## Final retained-native comparison

The final candidate includes the addressed physical-step index and separate SQL
shapes for one-step/all-step reads. The complete operation was replayed again
after those changes. The earlier candidate trace is retained as an intermediate
measurement; the table below uses `final-native-replay` only.

| Complete retained operation | Baseline | Final candidate |
| --- | ---: | ---: |
| Client SQL | 29,001 | 28,340 |
| Writing client SQL | 17,056 | 16,567 |
| Export client SQL | 2,862 | 2,690 |
| PostgreSQL top-level execution, including nested work | 25.157 s | 19.273 s |
| PostgreSQL temporary blocks read / written | 2,061,520 / 21,900 | 0 / 0 |
| PostgreSQL top-level WAL bytes | 65,122,163 | 65,230,466 |
| Client SQL elapsed | 30.548 s | 24.974 s |
| Sum of measured phase wall times | 676.306 s | 680.159 s |
| Process peak RSS bytes | 1,212,366,848 | 1,055,490,048 |
| Generation / count / research / speech responses | 84 / 84 / 28 / 2 | 84 / 84 / 28 / 2 |

The final script and master WAV match the original exactly. Every native request
matched under the existing benchmark's metadata/opaque-version substitutions;
completed resume consumed no additional response. Logical object calls and bytes
are identical (the retained worker counters also include the auxiliary cold read).
The compact complete metrics and current-fixture comparison are in
`measurements.json`; raw SQL statements, requests, responses and exports remain in
`tmp/generation-operation-audit-2026-12-01/`.

Database execution decreased by about 23%; application statement count decreased
by 2.3%. **No end-to-end speed improvement was established.** The cold run remains
dominated by local inference and audio processing. Peak RSS and timings are single
observations, not stable workload guarantees. PostgreSQL top-level time already
includes nested work; nested totals must not be added to it. State maintenance
adds bounded trigger work; WAL grew by approximately 0.17%, rather than moving
unmeasured writes outside the operation.

The complete replay ran actual local retrieval/indexing, persistence, tools,
FFmpeg, assembly and export. External responses and extraction outputs were
retained fixtures. Source-fetch callback counts and remote storage traffic were
not independently instrumented in that historical harness; the current complete
fixture separately measures its fetch/provider calls. Document-count scaling is
covered by the existing bounded streaming tests and the retained corpus, not by
a qualified arbitrary-corpus or multi-user performance model.
