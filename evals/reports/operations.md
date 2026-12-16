# Operational checks

## Interface

The December 2026 web tests ran the coordinator on a migrated PostgreSQL database with local replacements for external providers. Review, byte-range playback, acceptance and receipt download incurred no further generation calls. Both mobile (390 × 844) and desktop (1280 × 720) were checked. The browser keeps provisional answers for the current episode and master. The server owns confirmed acceptance and repair. Answers for an old master cannot authorize work on its replacement.

On the original December web fixture, loading the plan and script fell from 54 to 38 SQL statements. A 64 KiB playback range fell from 124 to 34. This measured complete HTTP responses over saved material. It did not measure live synthesis or large-document growth.

A recognition budget test reserved $0.27 for 45 minutes. An 18-minute repair and an authorized retry brought the reservation to $0.486. The next three minutes exceeded the ceiling and were blocked before submission. Retrying the blocked audit or resuming a completed master sent no duplicate requests. The reservation includes uncertain deliveries. It is an upper bound on possible charges.

## Casting

The audition and episode preparation paths share the show configuration. Checks covered stable speaker identities across renames, role swaps, old show revisions and the distinction between trial and episode contexts. The installation returned two locale-specific voices alongside 30 studio voices. Catalog availability varies by installation. Selecting a voice provides a duration estimate. Calibration and listening require a recording.

## Listening

On 15 December the listening copy used ten parts and removed 18 written stage directions before synthesis. Recognition covered all 138 turns. At turn 109 a host sounded like the other host despite a perfect word match. A listener identified it. Only that turn was recorded again and both joins were checked. The MP3 had eight chapter markers. Some pronunciations remained unclear.

The [speech projection](../../backend/src/podgen/audio/synthesis/speech.py) recognizes explicitly marked directions and preserves the editorial text. The application prepared nine parts on the same script. The listening MP3 therefore cannot establish exact parity with the application WAV. Recognition alone cannot certify speaker identity.

## Persistence and resume

The 1 December acquisition-to-resume comparison reduced SQL statements from 9,145 to 6,932 for one short document and from 13,576 to 11,301 for 32. The paired WAV files matched. This established a reduction in fixed overhead. Fetching and indexing still scale with source count.

During the repository cleanup, the [hour-long episode test](../../backend/tests/web/test_hour_recording.py) exercised four follow-ups, recording, assembly and a completed resume on PostgreSQL with local transports. The before and after measurements were 10,728 and 10,416 SQL statements, 13.25 and 13.33 seconds, and 1.14 and 1.18 GB peak process memory. Direct reads (1,699,528 bytes), streamed reads (3,488,245 bytes) and published object lengths (3,470,942 bytes) matched. These counters include verification and are not physical disk traffic. Resume made no additional provider requests. One sample cannot establish a speedup, memory trend or live delivery quality.

After separating the runtime, provider and storage packages, the same test used 10,416 SQL statements on both versions. The three byte counts above also matched, and resuming the completed run made no new provider calls. One paired run took 14.72 and 13.67 seconds with peak process memory of 1.09 and 1.04 GB. The transports were local. This checks the amount of work and cannot establish a speedup or live provider latency.

The project access and episode checkpoint changes kept all four counters above unchanged. The first separate runs took 12.87 and 17.32 seconds, with other tests populating the database between runs. Repeating both versions back to back on that populated database took 13.84 and 13.36 seconds with peak process memory of 1.11 and 1.10 GB. Neither comparison establishes a speed change. Both used local transports and resumed without another provider call. The [interrupted reservation test](../../backend/tests/test_episode_progress.py) also stopped before the child journal existed and resumed the saved command without repeating research.

The [journal lookup test](../../backend/tests/test_execution_control_growth.py) read two parent records with two SQL statements at 0, 128 and 4,096 unrelated events. The query plan visited two rows at the largest size. The [event reader test](../../backend/tests/test_model_turn_batch_reads.py) checks the actual groups of identifiers sent to PostgreSQL and the full ordered contents of 129 events.

An older staging format still checks access to the entire input set. Revoking the unused fixed plan can therefore block an own-plan run even though the selector omitted the text. The [access regression tests](../../backend/tests/test_own_plan.py) distinguish selection from authorization.

## Episode SQL baseline

At `79800c63` the [60-minute target fixture](../../backend/tests/web/test_hour_recording.py)
ran on isolated PostgreSQL with simulated providers. The local control substituted
`Studio` for `Recording`, omitted the four research handoffs and the result selection,
and still required assembly and a completed resume. Both counts start at the test
body, after shared fixtures. They include 82 statements to create test profiles
and inputs. The test calls the coordinator directly after HTTP preparation.

| Operation | No follow-ups | Four follow-ups |
| --- | ---: | ---: |
| Test setup and HTTP preparation | 145 | 145 |
| Initial research and materials | 332 | 332 |
| Research handoffs | 0 | 2,081 |
| Planning, writing, dialogue and reviews | 4,029 | 7,504 |
| Audio | 277 | 277 |
| Coordination including completed resume | 21 | 77 |
| **Client SQL statements** | **4,804** | **10,416** |
| Transactions | 838 | 1,822 |
| Model submissions / count calls | 20 / 20 | 25 / 25 |

In the four-follow-up run, 468 reads repeated the same SQL and parameters in
the same transaction. Of 1,373 standalone membership reads, 350 acquired a share
lock. These counts overlap other categories. Matching SQL alone does not prove
that two permission decisions are interchangeable.

After successive handoffs, [resume](../../backend/src/podgen/runtime/evaluation/technical_recovery.py)
refreshed 2, 4, 6 and 8 existing input sets. Refresh alone took 44, 88, 134 and
180 statements. All 46 resource insertion batches during refresh matched earlier
SQL and parameters. The [freshness check](../../backend/src/podgen/persistence/execution/live_query.py)
compares every owner’s project version, which also advances on unrelated artifact
inserts. Investigate this first. Even eliminating all 446 refresh statements
would leave most of the total.

This comparison also changes model turns and resumes. The difference cannot be
attributed solely to research. Both runs used one synthetic audio response.
Neither measured a real hour of audio, worker contention or total server work.
See the [backend work order](../../docs/podcast-production/07-implementation-plan.md#backend-release-work-order)
for the controlled comparisons required before drawing capacity conclusions.

### Release comparison contract

The [handoff probe](../../backend/benchmarks/test_episode_handoffs.py) uses the
same HTTP and coordinator fixture as the hour-target regression. Each sample
starts a fresh process with a clone of the same migrated PostgreSQL template.
The test starts after shared fixtures and ends after completed resume. It
includes test setup, HTTP, every coordinator invocation and final assembly.
Export and the append control have separate counters. Server and object totals
for the full process include both. Do not sum inclusive phase totals.

Frozen source at `e1072b61`, PostgreSQL 17.11, simulated responses, one audio
submission. Each generation also has one count request. Tool calls count
individual requested actions, including multiple actions in one response.

| Follow-ups | SQL by coordinator invocation | SQL through resume | Transactions | Generations / tools | Export SQL | Read before / after append |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 0 | 4,655 | 4,804 | 838 | 20 / 10 | 944 | 4 / 31 |
| 1 | 1,260 + 4,728 | 6,137 | 1,083 | 22 / 12 | 1,051 | 4 / 85 |
| 2 | 1,260 + 1,208 + 4,865 | 7,482 | 1,326 | 23 / 14 | 1,158 | 4 / 140 |
| 4 | 1,260 + 1,208 + 1,308 + 1,405 + 5,086 | 10,416 | 1,822 | 25 / 16 | 1,372 | 4 / 252 |

Each row adds 82 setup, 63 HTTP and 4 completed-resume statements to its
coordinator total. Assembly accounts for 277 in the last invocation. With
four handoffs there were 131 checkpoint inserts. The unrelated policy append
caused nine replacements, 252 statements and 19 transactions on the next
cold plan-history read. The [document probe](../../backend/benchmarks/test_episode_operation_scaling.py)
includes export and two completed resumes. At 1, 8 and 32 documents it took
5,541, 6,273 and 8,949 statements with 17 submissions, including both plan
qualification readings.

Release budgets for this fixture are at most 4,000 / 8,000 statements and
750 / 1,500 transactions for zero / four returns, no additional read work
after the unrelated append and no new provider calls on completed resume.
The same work on a populated clone must meet the same bounds. An optimization
also needs unchanged decisions, content and accounting, and an explanation
of any increase in server work, object traffic or memory. Use structural
checks for growth and repeated work in the regular suite. Exact timings and
these fixture-specific budgets belong to the opt-in probes.

The populated template contains a completed episode and the journal growth
fixtures (4,288 runtime records, 4,227 invocation events). The initial no-return
sample again took 4,804 statements and 838 transactions. The
[ownership matrix](../../docs/podcast-production/current-execution-state.md#execution-input-ownership)
and [access cases](../../backend/tests/test_execution_dependencies.py) cover
replacement, revocation, visibility through older ancestors and external
catalog owners. Their decisions are independent of the expansion algorithm.

### Change-sensitive authorization

The populated four-handoff control also matched its fresh baseline (10,416
statements, 1,822 transactions). Separately, the eight-generation action in
the [dependency tests](../../backend/tests/test_execution_dependencies.py)
was measured on the original and combined dependency/lock changes.

| Trigger | Original SQL | New SQL | Generations rebuilt before / after |
| --- | ---: | ---: | ---: |
| Same facts | 3 | 2 | 0 / 0 |
| Unrelated append | 228 | 2 | 8 / 0 |
| Replacement | 229 | 82 | 8 / 7 |
| Revoked approval | 228 | 81 | 8 / 7 |

The unrelated append no longer rewrote 377 resources. SQL parameter representation
size for this case fell from 292,689 to 727 bytes. Rebuilding after a replacement
still writes every required row of an affected generation. Privacy and membership
remain live decisions. A populated downgrade from 0045 through 0044 to 0043 and
upgrade to 0045 preserved row counts and checksums of the six source/expansion
tables (35 projects, 221 sets, 219 expansions, 4,157 resources, 8 revalidations,
6 revocations). The change index is reconstructed on upgrade.

### History and list reads

The [timeline test](../../backend/tests/web/test_episode_history.py) exercises a
populated migration, live appends and keyset pagination. The timeline is derived
from immutable coordinator events. Every append checks the preceding desired
state through the run/revision index. Only externally visible transitions need
an additional row. Dropping and rebuilding the projection reproduces the labels.

With 0, 128 and 4,096 repeated writing events between research and audio, the
old HTTP history route read 2, 130 and 4,098 events. The new route reads 2, 3
and 3 milestones. It uses two client statements including project authorization,
down from three. At 4,096 repeats the median of five local requests changed
from 21.74 to 2.11 ms. EXPLAIN ANALYZE showed 82 vs 6 shared buffer hits for
the page query. The 50-item list plus lookahead now reads PostgreSQL's advisory
lock view once instead of 51 times (257 vs 157 buffer hits, two client statements
in both cases). These timings exclude network latency.

### Publication, concurrency and recovery

A bounded publication owns one repeatable-read transaction and locks the project
and current membership before writing. Role, graph and blob facts can be shared
for identical inputs in this snapshot. Each audience still checks its own rules.
A newly published identity, an access mutation or a savepoint change invalidates
the affected facts. Remote object I/O releases read snapshots. Staging, provider
requests and polling happen outside the publication retry. A failed commit with
an uncertain result cannot enter the retry loop. See the
[publication races](../../backend/tests/test_archive_authorization.py),
[access checks](../../backend/tests/test_publication_role_facts.py) and
[checkpoint interruption cases](../../backend/tests/test_checkpoint_publication.py).

An isolated research publication comparison on schema 0045 included manifest,
intent, receipt, job, progress, individual document writes, a replay and a batch
read. The later atomic HTTP receipt change is included in the whole-episode
comparison below. Repeats here count identical SQL and parameters in the same
transaction.

| Documents | Client SQL before / after | Repeats before / after | Bytes stored in each case |
| ---: | ---: | ---: | ---: |
| 1 | 94 / 55 | 30 / 0 | 4,130 |
| 20 | 474 / 264 | 163 / 0 | 81,983 |
| 100 | 2,081 / 1,150 | 723 / 0 | 409,823 |

At 100 documents, traced Python peak allocations were 5.49 / 3.58 MB and elapsed
time was 1.83 / 1.03 s in one pair. Each document still has its own durable
publication. Locks and post-upload reads are separate from preflight checks.

Six rounds at each of 2, 4, 8 and 12 writers, across three scenarios, completed
468 deliveries and produced the expected 336 distinct records. At 12 writers
the median results were as follows. PostgreSQL logged no lock waits above the
one-second threshold. The two-second retry window limits the start of a retry
and does not cap a query blocked on a lock.

| Concurrent publications | Statements | Rolled back retries | Wall time (ms) |
| --- | ---: | ---: | ---: |
| Different projects | 36 | 0 | 22.7 |
| Different operations in one project | 62 | 26 | 95.1 |
| Duplicate operation in one project | 79 | 32 | 158.7 |

A cold source reader asked for one 24,246-byte document from an already admitted
set. At 1, 8, 16 and 32 documents the earlier implementation opened all of them,
using 29 / 64 / 104 / 185 statements and 4 / 11 / 19 / 35 transactions. The
[bounded restoration path](../../backend/tests/test_source_handoff_index.py)
opened one object using 24 / 24 / 24 / 25 statements and three transactions in
every case. Three cold reopens at eight documents gave identical work and no
external requests. The material catalog and its authorization are still checked.
A separate comparison of the recovery changes alone reduced material restoration
and additions from 826 to 406 statements over four handoffs. All 25 requests
matched except run and invocation identity. Read and published bytes matched.

### Checkpoint and exchange costs

The four-handoff comparison has 131 checkpoint inserts on both revisions.
The private writer used 1,965 / 1,355 statements (15.0 / 10.3 per insert)
across the same 226 transaction starts. This includes 95 preflight checks
before transferring objects. The zero-handoff case kept 102 inserts and
182 transaction starts, with 1,530 / 1,089 statements. Preflight and final
publication must see live privacy and entry denials on opposite sides of I/O.

On the same four-handoff path, advancing hosted research (excluding Exa answer
processing) changed from 670 statements / 113 transaction starts to 365 / 74.
Before the additional access checks below,
Exa contents loading changed from 120 / 40 to 80 / 30. The immutable intent is
still committed before submission. A [response, its blob identity, job and
cursor](../../backend/tests/test_hosted_research_head_persistence.py) now
commit together. The live response is decoded once. A restart reopens committed
bytes only when required. An interrupted upload can leave unreferenced object
bytes. A missing receipt for an existing submission keeps the outcome unknown.

The runtime reference trigger comparison covered 58 retained records with 207
references, including duplicate fields and numeric and NUL edge cases. Both
walks agreed. Local elapsed time for the comparison input was approximately
0.55 / 0.08 s. Live denial checks, charge facts and recovery operations are
separate from this derived index.

### Release checks on interrupted work

The first direct advance of a pre-projection research archive now reads the
committed head in a new snapshot. A preceding status request used to mask
the missing head. An evaluator can still preserve an arriving response when
[permission to reuse the source](../../backend/tests/test_exa_source_access.py)
has been withdrawn. Polling, requesting another contents batch and admitting
the returned material each require generation access.

An isolated comparison of preparation, initial submission, Exa Contents and
a second read of the saved responses used 118 / 132, 141 / 169 and 325 / 465
statements for 1, 12 and 100 links respectively. These fresh checks added
14 statements per batch across the two reads. In the 100-link run, a single
submission and ten simulated contents calls wrote 159,148 bytes and read
159,006 on both versions. The second read made no submissions. Traced Python
peak was 1.83 / 2.12 MB and elapsed time 0.56 / 0.76 s. This comparison
excludes indexing and durable publication of individual pages.

[Background receipt tests](../../backend/tests/test_reader_background.py)
cover a usable response with missing or invalid price details, a later
correction after restart and an explicit rejection. The former lost its
reservation or failed before recording the response. The corrected path
preserves uncertain exposure, accepts a later priced receipt and keeps
its cost on a subsequent incomplete replay. Confirmed rejection releases
the hold. These are provider cost facts in the execution journal.
