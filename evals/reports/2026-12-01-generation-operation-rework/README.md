# Complete-operation read ownership rework

The earlier 2.3% statement reduction did not establish a systemic performance fix.
This report preserves that history and measures the further changes. No paid
dispatch was used. Whole-backend readiness and a stable production speedup are
not established.

## Operation ownership

The existing prepared-input owner authorizes bounded unions for checkpoint parents,
semantic evidence, history and archive batches. Owner, purpose, full binding and
read requirement remain distinct. An action proves its matching read only in the
same metadata snapshot; read never proves action. Stale expansions, membership
withdrawal and historical entry/owned-byte denials remain live.

Private metadata reads load membership, run identity, exact input ownership and
entry denial flags with the requested descriptor. Existing non-deferrable foreign
keys prove the entry's exact run/input relationship. These facts feed the existing
transaction-local authorization owner. Run inspection retains its original-actor
restriction; archive inspection retains project evaluator access. Missing-run
inspection still checks current membership. No permission cache survives I/O.

Research material views carry their execution owner into locator/audit consumers.
The immutable manifest is passed through model/tool execution, accounting and
export. Budget recovery/export share one bounded stage snapshot. Charge facts
use a batched latest-fact read. Research selections project metadata and open only
selected receipts, preserving their exact hashes and order. Search inference runs
outside the outer source-read snapshot; the prepared index checks action rights
and current source-byte revocation explicitly.

## Current complete production path

The existing full fixture includes acquisition, planning/revision, independent
readings, writing, audio, export and completed resume. Its SQL changed from
9,146 to 6,902
(24.5% fewer).
Both versions use identical stack instrumentation and fresh migrated databases.
Providers are explicit doubles; this does not measure real API latency or
editorial quality.

| Distinct short source documents | Before SQL | After SQL | Reduction | Before / after seconds |
| --- | ---: | ---: | ---: | ---: |
| 1 | 9,145 | 6,932 | 24.2% | 17.123 / 8.676 |
| 8 | 10,113 | 7,900 | 21.9% | 20.135 / 12.238 |
| 32 | 13,576 | 11,301 | 16.8% | 63.065 / 17.943 |

All paired current requests match after transport UUID and opaque catalog/result
version normalization. Every pair has identical master WAV and logical object
calls/bytes. Generation/count/research/speech calls remain 15/15/1/1; fetch calls
equal the document count. The fixed read overhead decreased. The per-document
acquisition/indexing work still grows with the corpus; this is not a claim of
constant-cost processing. Timings and process peak RSS are single observations.

## Large retained-native operation, same completed document projections

Both versions start with identical completed immutable document computation copied
from the earlier successful offline run. No run memberships, permissions, journal
facts or provider receipts are imported by that setup. Current input admission,
run membership, authorization, ranking inference, native model requests, FFmpeg,
assembly, export and resume execute normally. This comparison must not be presented
as a cold-index comparison or compared directly with the previous cold timings.

| Complete retained operation with ready document projections | Before | After |
| --- | ---: | ---: |
| Client statements | 26,037 | 23,638 |
| Writing statements | 14,092 | 12,519 |
| Export statements | 2,862 | 2,064 |
| PostgreSQL execution including nested work | 27.220 s | 24.554 s |
| Sum of measured phase wall times | 552.216 s | 548.761 s |
| Temporary blocks read / written | 2,061,520 / 21,900 | 0 / 0 |
| WAL bytes | 27,372,191 | 27,621,341 |
| Process peak RSS bytes | 1,224,212,480 | 994,951,168 |

The statement reduction is 9.2%.
There is **no demonstrated material end-to-end speedup** in this retained scenario.
Local model computation and audio dominate. Top-level database execution already
includes nested work; the two totals must not be added. Client counters include
transaction setup and the retained harness's executemany counting convention,
not remote round trips. Object counters exclude cached Unicode projection reads.

The final native oracle passes: 84 generation, 84 exact-count, 28 research and
2 speech responses; identical final script/master WAV; identical logical object
calls/bytes; completed resume consumes no additional provider response. No native
oracle rule was weakened. Current-release planner instructions differ from the
available historical tape, so this comparison applies the operation changes to
historical release f6a58495. Present production code is qualified separately by
the current full fixtures and growth probes above.

## Rejected measurements and checks

An intermediate union query reduced statement count while increasing database
execution to 31.381 s. It was rejected. A materialized/unnested single-set request
prevented the planner from keeping the scalar predicate. The final common query
inlines requests and uses a scalar shape for one set. Paired reads over eight
real input generations (about 1,150 resources each, both read/action) reproduce the
old single-set result and cost. Raw EXPLAIN plans and repeated timings stay in tmp/.

A later cold historical replay failed because the test backport accidentally copied
a current-only lineage dependency into f6a58495. It is not counted as qualification.
The backport was corrected and the paired complete runs above passed. The rejected
cold intermediate trace and failed replay remain available rather than being
relabelled as final results.

109 selected tests plus three additional input-union contract tests pass on final
source with evals/reports/ absent. They include
fresh membership/actor boundaries, checkpoint retry/concurrency/rollback, entry and
source withdrawal, late exact-count receipts, cross-run semantic provenance over
more than 64 facts, stage isolation, 0/128/4,096 extra observations, ordinary solo
production, export and resume. Earlier 104- and 50-test runs are retained as
intermediate checks, not added to the final count. Existing streaming bounds above
64 documents/two million characters/12,000 chunks were checked in the earlier pass;
no new streaming algorithm or memory bound is claimed here.

The whole backend suite is not green. Four additional source-excerpt release
fixtures fail on a profile stub missing data_retention_policy_ref before these
operations. The known audio, schema, release-fixture and migration-fixture defects,
and eight genuine v1/v2 fixture skips, remain in the
[previous report](../2026-12-01-generation-operations/README.md).
Large current-release native replay, multi-user/multi-project load, genuine v1/v2
migration/resume, remote S3 traffic and stable latency/RSS scaling remain unverified.

Raw evidence is in tmp/generation-operation-rework-2026-12-01/: complete exports,
provider receipts, warm-before/warm-after, current/growth probes, rejected traces,
SQL attribution, plans and test logs. The earlier baseline remains under
tmp/generation-operation-audit-2026-12-01/. The optional benchmark projection seed
imports only completed content/configuration computation and checks existing
bindings/chunks before publication; normal authorization is always rebuilt.

Production implementation: b8abb6c0. Current baseline: a03078fb. Qualification
uses an isolated source snapshot without the concurrent web-interface changes.
