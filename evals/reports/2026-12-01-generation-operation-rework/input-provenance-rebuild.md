# Episode input authorization after the provenance rebuild

The provenance reader and its follow-up batch projection implement the [diagnosis](access-diagnosis.md). Required runtime roots share one bounded authorization in each metadata snapshot. PostgreSQL verifies immutable identities when an input expansion is stored, then intersects the requested inputs with current access restrictions on every fresh read or action. The owning roles come from the actual resource owners. Historical generations retain their own identities.

## Current release

| Complete operation | Before | After |
| --- | ---: | ---: |
| One-document episode, all client SQL | 6944 | 6309 |
| Prepared-input checks in that episode | 1158 | 557 |
| During audio | 180 | 18 |
| During export | 258 | 106 |
| Server execution of prepared-input checks, ms | 962.4 | 57.5 |
| Shared-buffer hits from those checks | 4,805,879 | 92,541 |
| Complete measured phase, seconds | 9.18 | 7.10 |
| Max process RSS, bytes | 1,179,189,248 | 1,054,736,384 |
| 32-document episode, all client SQL | 11312 | 10677 |
| Prepared-input checks | 1282 | 681 |
| Server execution of those checks, ms | 1998.5 | 280.9 |
| Shared-buffer hits from those checks | 7,950,833 | 632,911 |
| Complete measured phase, seconds | 14.39 | 12.30 |
| Max process RSS, bytes | 1,039,564,800 | 1,554,776,064 |

All 18 audio transactions still check current access. Each now issues one combined query instead of ten. Total one-document audio SQL fell from 467 to 305. Acquisition still accounts for 200 statements with one document and 3,334 with 32. Source acquisition and the journal's durable writes have different costs from input authorization.

Each run completed research, acquisition, planning, revision, independent readings, writing, audio, export and completed resume using provider doubles and fresh PostgreSQL. Each pair produced the same WAV and model requests after the existing transport UUID and opaque result/catalog version normalization. Counts stayed at 15 model generations, 15 counts, one research call and one speech call. Fetches equalled the number of documents. Object operations and bytes matched exactly, including 5,925,024 bytes streamed in the small fixture and 6,341,745 in the larger fixture.

The product commits are `a94d0c57` and `e64c22a5`. The final schema revision is `0040_batched_input_bindings`. The current baseline was an isolated checkout at `150673c5`. The candidate was an isolated snapshot of `e64c22a5`, including migration 0038 from the intervening web changes. The episode service itself was identical. Both versions used the same SQL call-stack and parameter observers. Database time above covers execution of the specific authorization statement. Planning, client overhead, writes that verify new bindings and other statements are outside that number.

## Large retained episode

Both versions ran the same original episode tape, starting from the same pre-episode database and completed document projections. Real retrieval inference, SQL, FFmpeg, assembly, export and completed resume ran locally. Only the persistence changes were applied to the historical product snapshot; its request contracts match the original tape. These runs were performed in the same qualification session, baseline first and final candidate second. Each was run once.

| Complete retained operation | Before | After |
| --- | ---: | ---: |
| Client SQL | 23638 | 22827 |
| Prepared-input statements | 2355 | 1586 |
| PostgreSQL execution of those statements, ms | 8728.2 | 383.9 |
| Shared-buffer hits from those statements | 12,801,793 | 501,840 |
| Total top-level PostgreSQL execution, seconds | 12.55 | 4.12 |
| Nested PostgreSQL statements, including triggers | 70,082 | 70,318 |
| WAL bytes | 24,998,841 | 26,685,229 |
| Sum of measured phase wall times, seconds | 286.49 | 276.41 |
| Max process RSS, bytes | 1,287,946,240 | 1,185,513,472 |

Missing or inconsistent bindings are projected once per changed batch of resources. Trigger work is included in the measured PostgreSQL totals. An intermediate row trigger added 8,500 nested statements to the retained episode and was replaced. The native request oracle passed, as did final script and master WAV comparisons. Both runs consumed 84 generation responses, 84 exact counts, 28 research exchanges and two speech responses. Completed resume issued five client statements and consumed no additional provider responses. The object store counters matched, including 715,198,973 streamed bytes and 414,302,686 published bytes. The store totals include the auxiliary cold outcome read and exclude cached Unicode projection reads. The SQL totals exclude that auxiliary read. Nested SQL and its time overlap the top-level measurements.

## Integrity and scope

152 selected PostgreSQL and runtime tests passed with evaluation reports absent, including 1, 10 and 65 generations. The 65-generation consumer issued two SQL batches and observed the concurrent withdrawal on its next read. The new regressions cover overlapping generations, a withdrawal committed by a second connection between steps, a foreign catalog revocation without a version bump, and a missing immutable target appearing after the expansion was written. The selection also exercises checkpoint retries, late receipts, publication conflicts, membership changes and source protections. The populated historical database migrated forward, back and forward again, verifying 13,826 resource rows with zero unmatched bindings on both upgrades. The new exception projection also restores correctly on savepoint rollback and removes repaired or deleted bindings.

The 12-generation retained database was also queried with 1, 4 and 12 sets under both read and action modes. Both SQL implementations agreed. Migration backfills stored input resources and adds indexes. Its lock duration on a production-sized installation was not measured. Real provider latency, remote object storage, simultaneous tenant load and a stable end-to-end speedup were not measured. Neither these selected tests nor the retained historical tape qualify the entire backend.

Raw traces, paired requests, server statistics, query plans, completed native exports and source snapshots are in `tmp/episode-access-rebuild/`. The `before-episode`, `release-episode`, `before-32`, `release-32`, `native-before` and `native-batch` directories contain the accepted pairs. Other candidate traces represent intermediate query shapes. The first isolated test invocation omitted a checked-in editorial input. The 152-test result comes from the corrected snapshot, with editorial inputs included and reports absent.
