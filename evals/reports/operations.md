# Operational checks

On a retained episode with 53 documents, [production and export](#cost-before-changing-operation-boundaries)
used 9,760 client SQL statements, down from 13,949. A signed-in user opening
the [episode list](hosted.md#account-and-library) used two. The
[fixture comparison](#combined-candidate) isolates the cost of follow-up
research. See [hosted qualification](hosted.md) for the worker, provider limits,
playback and recovery.

## Single writing journal

Compared `691d5570` and `8d274f79` using separate PostgreSQL 17 databases,
the file adapter and simulated providers. The document
and handoff cases include
export and completed resume. The last column counts top-level and nested
PostgreSQL statements whose SQL mentioned any retired table. A mention
counts even when a branch did no work. These counts overlap client SQL.

| Operation | Client SQL before / after | Transactions before / after | Retired table mentions before / after |
| --- | ---: | ---: | ---: |
| One document | 1,296 / 1,291 | 429 / 428 | 47 + 93 / 0 |
| 32 documents | 2,760 / 2,755 | 805 / 804 | 47 + 93 / 0 |
| No follow-ups | 1,354 / 1,346 | 459 / 457 | 53 + 102 / 0 |
| Four follow-ups | 3,367 / 3,351 | 1,069 / 1,063 | 73 + 131 / 0 |

All four pairs matched on master SHA-256, provider calls, logical object calls
and byte counts. Model requests matched after normalizing UUIDs and hex digests.
The 32-document case read 5,668,754 bytes and published 3,221,821. Four
follow-ups read 6,424,940 and published 3,470,942. PostgreSQL top-level calls
on four follow-ups rose from 5,609 to 5,747 despite fewer client statements.

Keep the single journal for simpler ownership. A speedup was not established.
The 32-document pair took 11.11 / 21.85 seconds and peaked at 984 / 573 MiB.
Another pair on populated databases took 11.23 / 13.36 seconds and peaked at
1,001 / 954 MiB. Production latency and memory remain unverified.

Migration tests verify that
older experiments block removal and that a clean database has no former tables.
Projection tests
verify that existing current descriptors survive the upgrade and accept new
events. The stage lookup
reads one matching row with 4,096 unrelated attempts.

On 24 December 2026 the links from step results to journal entries were removed
(migration `0082_no_execution_links`). In the Louvre database, 406 of 456 links
repeated locators already stored in the result, and the other 50 pointed at the
entry that published it. Source access had been decided by project role alone
since 18 December, so the links no longer guarded a read. A result is now
recognized by its contract, and publishing the same result twice is a conflict.
The journal, the results and the current state tables hold different data and
stay separate. Request and response bodies exist only in PostgreSQL. The object
store holds no second copy.

## Reusing writing results and reading live access facts

The document and
follow-up cases cover a
whole episode through export and completed resume. Separate PostgreSQL 17
databases ran the same case sequence for `68bf9ce3` and `3f6328c3`. Counts
include fixture setup, file storage and simulated providers. The access column
counts client statements with `runtime_access.require` in the captured stack.
It overlaps the total. See the [hosted order](hosted.md#editor-order-after-the-writing-and-storage-changes)
for actual worker commands and HTTP boundaries.

| Case | Client SQL before / after | Transactions before / after | Runtime access SQL before / after |
| --- | ---: | ---: | ---: |
| 1 document | 1,407 / 1,296 | 435 / 429 | 278 / 202 |
| 8 documents | 1,722 / 1,604 | 512 / 506 | 313 / 230 |
| 32 documents | 2,922 / 2,760 | 811 / 805 | 500 / 373 |
| 0 follow-ups | 1,464 / 1,354 | 465 / 459 | 276 / 201 |
| 1 follow-up | 2,040 / 1,889 | 624 / 618 | 417 / 303 |
| 2 follow-ups | 2,574 / 2,385 | 777 / 771 | 561 / 411 |
| 4 follow-ups | 3,632 / 3,367 | 1,075 / 1,069 | 849 / 627 |

Keep the committed reading and rewrite pair for the next review and pass
the validated outcome straight to recording. Reload it on restart. Preserve
live membership and withdrawal checks at the next boundary. The cold graph
query now includes storage and provenance facts. Only immutable topology
crosses transactions. An additional research handoff still costs about 503
statements including writing, down from 542. The number of transactions fell
by only six per episode.

All seven pairs matched on provider counts, bytes published and master digest.
The captured model requests matched after normalizing UUIDs and 64-character
hex digests. With 32 documents both runs used 17 counts, 17 model submissions,
10 tool calls, 32 fetches and one synthesis. Reads fell from 5,729,176 to
5,668,754 bytes. Writes stayed at 3,221,821. With four follow-ups, reads fell
from 6,490,844 to 6,424,940 bytes. Writes stayed at 3,470,942. Each run used
25 counts, 25 submissions, 16 tool calls and one synthesis.

PostgreSQL top-level rows fell from 21,832 to 19,300 for 32 documents and
from 13,246 to 11,423 for four follow-ups. On the latter case buffer hits rose
from 230,420 to 254,131 and WAL from 2,226,053 to 2,355,750 bytes. Fewer client
round trips do not imply uniformly lower server cost.

Peak process RSS at 32 documents was 1,148 / 1,231 MiB. At four follow-ups it
was 1,009 / 1,554 MiB. Fresh processes in baseline, candidate, candidate,
baseline order reached 1,165, 1,470, 1,284 and 1,237 MiB. A further instrumented
pair reached 1,188 / 1,234 MiB, including 1,188 / 1,051 MiB by the end of ONNX
network construction. Every instrumented peak occurred during the initial run.
No later handoff, resume or export raised it. The candidate tended to peak
higher. The cause and the effect under concurrent load remain open. The
single-pair wall times of 10.76 / 9.47 seconds at 32 documents and 10.24 /
8.77 seconds at four follow-ups do not establish a speedup. Two follow-ups
took 7.20 / 8.03 seconds. Real provider latency and large retained production
episodes were outside this comparison.

## Execution after the architecture review

The document growth
and research handoff
tests include production, export and resume. Two copies of the same PostgreSQL
17 database ran the cases in the same order. Only the second was migrated to
0058. Each pair used the same embedding model, local storage and simulated
providers. Counts compare `8a2a3387` with `b8853e67`.

| Operation | Client SQL before / after | Transactions before / after | Checkpoints in either run |
| --- | ---: | ---: | ---: |
| 1 document | 1,432 / 1,410 | 442 / 439 | 93 |
| 8 documents | 1,824 / 1,725 | 540 / 516 | 93 |
| 32 documents | 3,288 / 2,925 | 911 / 815 | 93 |
| No extra research | 1,493 / 1,467 | 472 / 469 | 102 |
| Four extra research jobs | 3,711 / 3,639 | 1,098 / 1,087 | 131 |

The marginal cost per source fell from 56 to 45 statements. An extra research
job still adds 543 on average, down from 554.5. These totals include the
subsequent writing work. Every pair matched on provider calls, repository
traffic and master digest. At 32 documents both runs read 5,729,176 bytes,
published 3,221,821 and made one research call, 32 fetches, 17 counts,
17 model submissions and one synthesis. The master was 432,102 bytes.

Reuse the committed journal head and one request projection per count
decision. Separate immutable input checks from fresh authorization.
Profiling the same workload reduced next-head computations from 186 to 93
and native count projections from 150 to 51. That profile included local
reading-stage edits. The table uses clean source snapshots.

At 32 documents PostgreSQL recorded 5,193 / 4,638 top-level calls,
6,054 / 5,574 nested calls, 22,262 / 21,835 top-level rows and
630,267 / 596,937 buffer hits. WAL grew from 4,342,305 to 4,402,258 bytes
despite fewer records. With four extra jobs buffer hits also rose from
399,033 to 406,620. A single pair cannot isolate page layout or checkpoint
effects. Peak RSS for 32 documents was 1,101 / 1,186 MiB. Repeated CPU
model loads varied widely. No memory or latency improvement is established.
This comparison leaves retained production episodes, deep unrelated history,
lock wait distributions and real provider latency unmeasured.

## Interface

The December 2026 web tests ran the coordinator on a migrated PostgreSQL database with local replacements for external providers. Review, byte-range playback, acceptance and receipt download incurred no further generation calls. Both mobile (390 × 844) and desktop (1280 × 720) were checked. The browser keeps provisional answers for the current episode and master. The server owns confirmed acceptance and repair. Answers for an old master cannot authorize work on its replacement.

On the original December web fixture, loading the plan and script fell from 54 to 38 SQL statements. A 64 KiB playback range fell from 124 to 34. This measured complete HTTP responses over saved material. It did not measure live synthesis or large-document growth.

A recognition budget test reserved $0.27 for 45 minutes. An 18-minute repair and an authorized retry brought the reservation to $0.486. The next three minutes exceeded the ceiling and were blocked before submission. Retrying the blocked audit or resuming a completed master sent no duplicate requests. The reservation includes uncertain deliveries. It is an upper bound on possible charges.

## Casting

On 19 December we compared the [episode compiler](../../backend/src/podgen/web/casting/compilation.py) with the first teller request from the 15 December recording. Explicitly selecting the existing teller on a show without a saved cast had replaced both characters with the neutral suggestions introduced on 2 December. The same selection now reproduces both characters and the original situation. A role swap retains the characters and voices, but uses a neutral relationship when the inherited situation could name the wrong teller. User-supplied relationships stay intact. New shows still start with neutral suggestions.

The audition and episode preparation paths share the show configuration. Checks covered stable speaker identities across renames, role swaps, old show revisions and the distinction between trial and episode contexts. The installation returned two locale-specific voices alongside 30 studio voices. Catalog availability varies by installation. Selecting a voice provides a duration estimate. Calibration and listening require a recording.

New two-host shows now default to the characters from [Pisa and the 15 December recording](editorial.md#which-recording-used-which-settings). The calm storyteller takes dry pleasure in details. The quick, skeptical journalist teases a longtime colleague. The descriptions omit fixed names, gender, topic and language so they survive renaming and role changes. Saved casts keep their own text. Switching from the solo default to two hosts applies the dialogue defaults.

Compared the old and restored defaults offline on the 15 December plan, research extracts and 137 archived replies, using the current recording prompts without the retired welcome. All 69 teller and 68 listener requests differed only in character and relationship text, including the teller's assignment fields. No script edits or new generation. The replay checks delivery, not how frequently the listener speaks.

## Listening

On 15 December the listening copy used ten parts and removed 18 written stage directions before synthesis. Recognition covered all 138 turns. At turn 109 a host sounded like the other host despite a perfect word match. A listener identified it. Only that turn was recorded again and both joins were checked. The MP3 had eight chapter markers. Some pronunciations remained unclear.

The [speech projection](../../backend/src/podgen/audio/synthesis/speech.py) recognizes explicitly marked directions and preserves the editorial text. The application prepared nine parts on the same script. The listening MP3 therefore cannot establish exact parity with the application WAV. Recognition alone cannot certify speaker identity.

### One sentence of context at a speech join

On 18 December we compared two joins in the Russian Louvre episode (16:23 and 22:36). For each join, Gemini 3.8 Flash TTS with Puck read the same short passage twice, once directly and once after the preceding sentence. Fish recognition and the local replacement boundary finder located both cuts in pauses. We joined each version to the same original audio with the episode's spacing and gain. Four synthesis calls and two transcriptions cost an estimated $0.0205 at the saved rates.

The transition at 22:36 sounded smoother with context. At 16:23 the new delivery still stood out. Even the repeated sentence sounded different across takes after matching loudness. With one pair per join, variation between takes could explain the preference. Keep the current default until repeated comparisons on full parts show a consistent benefit.

For the other two joins, the control came directly from the episode MP3. Both variants shared identical audio before the join. The new reading at 06:24 sounded less emphatic on the first phrase. At 11:48 the delivery still changed audibly. Both automatic cuts preserved the first word. These comparisons also vary passage length and take, so they cannot isolate the effect of the added sentence. Two short readings and their transcriptions cost an estimated $0.0108.

## Persistence and resume

The 1 December acquisition-to-resume comparison reduced SQL statements from 9,145 to 6,932 for one short document and from 13,576 to 11,301 for 32. The paired WAV files matched. This established a reduction in fixed overhead. Fetching and indexing still scale with source count.

During the repository cleanup, the [hour-long episode test](../../backend/tests/web/test_hour_recording.py) exercised four follow-ups, recording, assembly and a completed resume on PostgreSQL with local transports. The before and after measurements were 10,728 and 10,416 SQL statements, 13.25 and 13.33 seconds, and 1.14 and 1.18 GB peak process memory. Direct reads (1,699,528 bytes), streamed reads (3,488,245 bytes) and published object lengths (3,470,942 bytes) matched. These counters include verification and are not physical disk traffic. Resume made no additional provider requests. One sample cannot establish a speedup, memory trend or live delivery quality.

After separating the runtime, provider and storage packages, the same test used 10,416 SQL statements on both versions. The three byte counts above also matched, and resuming the completed run made no new provider calls. One paired run took 14.72 and 13.67 seconds with peak process memory of 1.09 and 1.04 GB. The transports were local. This checks the amount of work and cannot establish a speedup or live provider latency.

The project access and episode checkpoint changes kept all four counters above unchanged. The first separate runs took 12.87 and 17.32 seconds, with other tests populating the database between runs. Repeating both versions back to back on that populated database took 13.84 and 13.36 seconds with peak process memory of 1.11 and 1.10 GB. Neither comparison establishes a speed change. Both used local transports and resumed without another provider call. The [interrupted reservation test](../../backend/tests/test_episode_progress.py) also stopped before the child journal existed and resumed the saved command without repeating research.

The former journal lookup test read two parent records with two SQL statements at 0, 128 and 4,096 unrelated events. The query plan visited two rows at the largest size. The event reader test checks the actual groups of identifiers sent to PostgreSQL and the full ordered contents of 129 events.

An older staging format still checks access to the entire input set. Revoking the unused fixed plan can therefore block an own-plan run even though the selector omitted the text. The access regression tests distinguish selection from authorization.

### Streamed Claude responses, 24 December

Claude requests now use the official SDK (`anthropic` 2.25.0) and stream the
response. The previous client waited up to 30 minutes on a silent connection,
which Anthropic advises against because networks drop idle connections. A
dropped response is an unknown outcome and resume can pay for it again. No
such drop is recorded in these reports; the change is preventive.

SDK retries, tracing and stream resumption stay off, so retry and spending
rules are unchanged. The API version still comes from the model profile. The
archive now holds the message assembled from the stream, not the raw response
bytes. After an interruption it also holds the partial message and the usage
reported so far. A stream that ends without its final event is never accepted.

Only `stream` changed in the request body. The SDK sends the key as a bearer
token. Checked offline against simulated event streams with tool turns,
compaction, schema recovery and four kinds of interruption. No paid call was made, so
delivery from the live service remains to be confirmed on the next
authorized run.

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

After successive handoffs, resume
refreshed 2, 4, 6 and 8 existing input sets. Refresh alone took 44, 88, 134 and
180 statements. All 46 resource insertion batches during refresh matched earlier
SQL and parameters. The freshness check
compares every owner’s project version, which also advances on unrelated artifact
inserts. Investigate this first. Even eliminating all 446 refresh statements
would leave most of the total.

This comparison also changes model turns and resumes. The difference cannot be
attributed solely to research. Both runs used one synthetic audio response.
Neither measured a real hour of audio, worker contention or total server work.
See the backend work order
for the controlled comparisons required before drawing capacity conclusions.

### Release comparison contract

The handoff probe uses the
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
cold plan-history read. The document probe
includes export and two completed resumes. At 1, 8 and 32 documents it took
5,541, 6,273 and 8,949 statements with 17 submissions, including both plan
qualification readings.

The [current handoff measurements](hosted.md#checkpoint-and-publication-round-trips)
cover setup, generation, export, completed resume and the unrelated policy control.
The release probe allows 1,100 statements and 350 transactions plus 450 statements
and 150 transactions per research return. A completed resume has at most four
statements and no new provider calls. The unrelated append must add no read work.
The same work on a populated clone must meet the same bounds. An optimization
also needs unchanged decisions, content and accounting, and an explanation
of any increase in server work, object traffic or memory. Use structural
checks for growth and repeated work in the regular suite. Exact timings and
these fixture-specific budgets belong to the opt-in probes.

The populated template contains a completed episode and the journal growth
fixtures (4,288 runtime records, 4,227 invocation events). The initial no-return
sample again took 4,804 statements and 838 transactions. The
ownership matrix
and access cases cover
replacement, revocation, visibility through older ancestors and external
catalog owners. Their decisions are independent of the expansion algorithm.

### Change-sensitive authorization

The populated four-handoff control also matched its fresh baseline (10,416
statements, 1,822 transactions). Separately, the eight-generation action in
the dependency tests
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
publication races,
access checks and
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
bounded restoration path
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
still committed before submission. A response, its blob identity, job and
cursor now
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

### Combined storage qualification

The same coordinator fixtures ran on `e1072b61` and `1b047227`.
The budgets above include HTTP preparation, each handoff, final
assembly and the read-only resume. Export and the unrelated append test are
counted separately here.

| Follow-ups | New coordinator invocations | SQL before / after | Transactions before / after | New export | Read before / after append |
| ---: | --- | ---: | ---: | ---: | ---: |
| 0 | 3,344 | 4,804 / 3,462 | 838 / 693 | 860 | 4 / 4 |
| 1 | 722 + 3,506 | 6,137 / 4,346 | 1,083 / 891 | 911 | 4 / 4 |
| 2 | 722 + 797 + 3,548 | 7,482 / 5,185 | 1,326 / 1,082 | 962 | 4 / 4 |
| 4 | 722 + 797 + 819 + 820 + 3,549 | 10,416 / 6,825 | 1,822 / 1,456 | 1,064 | 4 / 4 |

Each row adds 68 setup, 46 HTTP and four completed-resume statements. At four
returns, the average additional cost including the extra model turns fell from
1,403 to 841 statements per return. The first return requires two more turns,
each subsequent return one. No identical read repeated inside a transaction on
the candidate through completed resume. An unrelated append changed no resource
sets. The populated template reproduced both endpoint SQL and transaction
counts. No paid service or live database was used.

The captured provider requests matched after replacing the run and invocation
IDs. At both endpoints there was one initial research request, one contents
call plus one contents/submit/get sequence per return, a count for every model
generation and a single speech request. No additional call occurred on resume.
The WAV hashes matched. At 1 / 8 / 32 documents the complete scaling operation
with 17 generations, the corresponding source fetches and two resumes took
4,197 / 4,761 / 6,856 statements.

#### Server and storage totals

Medians of three interleaved pairs per endpoint include export and the
append control. Database time counts the inclusive top-level statements.
Neither fixture spilled to temporary files.

| Complete operation | Zero before / after | Four before / after |
| --- | ---: | ---: |
| Client statements | 5,791 / 4,337 | 12,052 / 7,904 |
| PostgreSQL top level | 8,101 / 6,291 | 16,457 / 11,407 |
| Nested statements | 17,751 / 3,164 | 26,565 / 6,995 |
| Top-level rows | 15,093 / 12,841 | 39,699 / 24,903 |
| Shared buffer hits | 356,014 / 257,104 | 1,217,539 / 598,498 |
| WAL bytes | 2,790,567 / 2,690,867 | 10,174,347 / 6,442,195 |
| Object bytes read | 6,077,760 / 6,075,965 | 7,237,736 / 7,227,645 |
| Object bytes published | 3,037,991 / 3,037,991 | 3,470,942 / 3,470,942 |
| Server execution (ms) | 652 / 462 | 1,425 / 869 |
| Wall time (s) | 9.10 / 8.73 | 15.56 / 12.00 |
| Peak RSS (MB) | 1,020 / 1,290 | 1,088 / 1,301 |

The pool also probes a reused connection before checkout. The driver sends
an empty command, invisible to both statement counters. Through completed
resume these round trips fell from 834 to 689 at zero returns and from
1,818 to 1,452 at four. Median cumulative local probe times were 50 / 43
and 101 / 78 ms. Database proximity matters for this workload.

At 32 documents, shared buffer hits fell from 1,530,105 to 856,437
and WAL bytes from 14,295,344 to 14,152,726. At eight documents WAL
grew from 5,208,305 to 5,255,059 bytes (+0.90%). Inserting the same 48
resource batches produced 48,586 extra bytes. The whole operation wrote
19,337 / 19,332 WAL records and dirtied 597 / 613 shared blocks. There was
no extra rebind or content upload. None of these probes produced a logged
lock wait above one second.

The synthetic runs show a higher median memory high-water mark. To isolate
it, two additional pairs tracked peak RSS across model construction and
inference. Immediately before local retrieval the process used 257 / 249 MB
and 261 / 243 MB. Loading the two ONNX networks alone raised those peaks to
928 / 1,056 MB and 926 / 925 MB. The final peaks were 1,102 / 1,121 MB
and 1,105 / 1,104 MB. These pairs on `bd5e480c` reproduced the same SQL,
provider requests and WAV. Considerable variation occurs within native model
loading. There is no demonstrated reduction in memory use. Size workers
against measured peaks under load, including retrieval.

#### Retained episode

The offline replay
used the 14 November hieroglyphs episode. The original writer (`1bac25fc`)
first committed the writing manifest using the retained research and fetch
responses. Both revisions then migrated the same in-flight snapshot, before
any model or speech submission. This preserves the original compiler settings.
The prior 28 research exchanges and source acquisition were outside these
timings. The coordinator fixtures above cover admission from scratch.

With outbound IP traffic blocked at the OS level, each run recomputed local
retrieval, checked all 84 native
generation requests and all 84 native counts, and replayed two speech responses.
The 53-document input, review evidence, individual counts and usage, total
reservation, research costs, accepted script hash and WAV bytes matched.
Each read 675,112,148 object bytes and published 379,061,814 bytes. A completed
resume took four queries and made no external requests.

| Retained operation | Before | After |
| --- | ---: | ---: |
| Client statements, including export | 13,949 | 10,223 |
| Writing / audio / export | 11,942 / 431 / 1,523 | 8,701 / 401 / 1,084 |
| Transactions | 2,556 | 2,346 |
| Top-level / nested statements | 19,687 / 40,268 | 15,541 / 23,785 |
| Rows | 90,027 | 76,105 |
| Shared buffer hits / reads | 7,110,006 / 929 | 4,198,622 / 881 |
| WAL bytes | 80,639,154 | 80,635,378 |
| Server execution (ms) | 13,186 | 8,598 |
| Wall time (s) | 398.33 | 301.93 |
| Peak RSS (MB) | 1,403 | 1,334 |

These are single-run measurements on an isolated local database. The
independent cold read used 13 additional statements in each case. No
temporary blocks were written. Most WAL came from the same 208 full-text
indexing batches (about 56 MB). The largest savings came during writing,
with little change in the work of the audio phase.

#### Migration and HTTP

A populated 0043 → 0046 → 0043 round trip preserved nine table checksums.
Both application revisions read writing revision 6. The older application
paused it at revision 7. The upgraded application observed the pause and
recorded a resume at 8. Rebuilding 12 expansions reproduced all 13,826
resource rows and bindings. Their order-dependent digest changed once when
the new deterministic order took effect, then stayed identical on the second
rebuild. Eight older private journal cases passed with both retained and
publicly reachable historical producer revisions.

On the same completed episode the HTTP probe
used 2 statements for the episode list, 2 for shows, 3 for detail, 14 for
script, 11 for plan and 9 for sources on both revisions. History changed
from 3 to 2. The first waveform request read 105,367,680 PCM bytes (25 SQL),
the next read none (24 SQL). A 65,536-byte audio range returned HTTP 206
with 22 statements. This was the local adapter with the original media
format. Hosted delivery requires its own object-store and access measurements.

At 4,096 runs with one show and one command per episode, an additional
prepared-query test exposed a library scan. With a generic plan, lookup by
ID inspected all 4,096 rows and the first page touched 24,713 shared buffers.
The [predicate change](../../backend/src/podgen/web/library.py) in `bd5e480c`
selects one run for detail and 51 for a page with lookahead. Both prepared
plan modes used the same indexes. Shared buffer hits for a generic first page
fell to 311 and elapsed database time from 11.27 to 0.21 ms. The regression
test checks row visits independently of timing and fixture-specific costs.

#### Work hidden by a stable query count

On one retained set with 1,126 requirements, adding 4,096 unrelated hash
revocations increased a single live check from 0.45 to 218 ms. The old join
rejected 1,466,368 pairs. Probing selected entries and their indexed hashes
took 1.49 ms with the same withdrawals. A separate test with 21,710 private
entries reached one hash only via a semantic link. At 4,096 and 65,536
unrelated withdrawals that check took 0.62 and 0.70 ms. Revoking the selected
hash closed access through the live, private, current and runtime readers.
The prepared-plan regression
checks both generic and custom plans. A twelve-set read with 65,536 past
dependency changes took 38.4 / 0.49 ms after switching to an indexed lookup
of the latest change per owner before checking individual subjects.

On 52 indexed documents (4,021 chunks) a generic query plan could repeat 52
index reads for each of the 52 documents while recovering aliases. Now only
the coordinates, hash and score are materialized within a search branch.
Twenty retained searches over three branches returned identical scores and
all 4,312 rows, including ordered aliases, in each of the three PostgreSQL
planning modes. On a completed index the 60 statements used 1,118,060 /
343,928 shared buffer hits with generic plans and 409,796 / 343,928 under
automatic selection. Elapsed time was 1.94 / 1.16 s and 1.16 / 1.20 s
respectively, with no temporary blocks. This is a separate query comparison,
not an estimate of inference latency.

At 520 documents with 40,210 chunks, one retained search returned all 288
expected rows across three 96-result branches. The generic plan took 8.34 /
1.36 s. Its buffer accesses fell from 4.48 million to 404 thousand. The custom
plan took 1.05 s in both cases with 343,300 / 305,831 accesses. At 4 MiB of
PostgreSQL work memory, temporary writes for the three statements rose from
313 to 1,722 blocks on the generic plan and from 505 to 1,916 (15 MiB) on
the custom plan. There was no spill on a single-document search in that same
index. Allow for temporary storage when serving broad queries in parallel.

An initial replay without planner statistics showed 9,297 unexpected calls
to the JSON normalization function. On a completed copy, each explicit
ANALYZE evaluated the partial index predicate on all 9,334 tool records.
The new function is visible as SQL inside that operation. Three ANALYZE
runs per implementation had median wall times of 412 ms before and 263 ms
after. Allowing the expression to be inlined hid those calls but cost 311 ms.
The release comparison runs ANALYZE and a checkpoint **before** starting
the counters, exclusively on disposable PostgreSQL clusters. Production
vacuuming and checkpoints remain enabled.

### Private media and worker storage

Two passes through [the native HTTP path](../../backend/tests/web/test_full_path.py)
used PostgreSQL, local files and offline provider fixtures. Both passed playback,
acceptance and download. The first pass already verified ranges. Grouping
assembly reads and resolving the grant, recording and block hashes in one
snapshot reduced work before opening storage. The second snapshot checks
permissions after the read. The SQL counts below cover complete HTTP requests.

| Request | Earlier SQL | Final SQL | Final audio bytes read |
| --- | ---: | ---: | ---: |
| 44-byte seek on a 432,102-byte master | 39 | 30 | 262,144 |
| 44-byte seek on a 2,160,102-byte master | 47 | 30 | 262,144 |
| Full accepted download after repair | 38 | 30 | 2,160,041 |
| Cold waveform on the larger original master | 62 | 52 | 2,160,102 |
| Saved waveform on that master | 40 | 30 | 0 |

Playback and download went from four transactions to two. The two original
masters reached 31 and 56 runtime records. Each seek loaded the immutable
graph once. Peak Python allocations for the seeks were 0.77 and 0.88 MiB.
These short fixtures fit in one 4 MiB delivery batch.

A separate storage trial used independent writer and reader clients on a
versioned loopback MinIO bucket. Starting from the resolved hosted binding
with 67 linked runtime inputs, a 901-byte seek used 12 SQL statements and one
262,144-byte GET. Sending 16 MiB used 27 statements and one 16 MiB GET. Live
authorization ran at entry and after each of four batches. The immutable graph
loaded once. Peak traced Python allocations were 12.5 MiB for the full read.
The process reached 156 MiB RSS including fixture setup. This trial preceded
the final snapshot consolidation and excludes episode resolution. A public
cloud link and concurrent hour-long downloads were outside the measurement.

The staged mixed publication used three SQL statements including the digest
insert. Concurrent writers kept a single binding. Three concurrent cold seeks
on a legacy local recording shared one full verification. Tests also covered
same-length corruption, deleted and restored S3 versions, withdrawal during
I/O, independent viewers and client disconnect. Three concurrent waveform
readers on MinIO produced one GET. No waveform survived a denied cold read.

Three consecutive writing locks each built one Unicode projection for two
bindings to the same bytes. All handles closed between locks. Eviction,
oversized documents, failed decoding and delayed child reads are covered by
[the projection tests](../../backend/tests/test_verified_text.py). See the
[retention and restore procedure](../../docs/operations/deployment.md#retention-and-restore).

### Hosted source requests

On a migrated PostgreSQL database, a funded worker claim ran with the production
episode guard and synthetic DNS and HTTP transports. Native measurements include
fetch, extraction and publication of a 1,515-byte text document. The Exa rows
cover ten reported links through URL selection, one Contents POST and durable
receipt capture. The empty provider result was delivered to a test consumer.
These rows exclude the later native fallback for each missing document.

| Operation | SQL before → after | Transactions | DNS calls | HTTP calls |
| --- | ---: | ---: | ---: | ---: |
| Native source | 57 → 57 | 13 → 13 | 2 → 1 | 1 GET |
| Native source with a redirect | 57 → 62 | 13 → 15 | 4 → 2 | 2 GET |
| Exa, one host | 38 → 42 | 11 → 12 | 10 → 1 | 1 POST |
| Exa, ten hosts | 38 → 51 | 11 → 15 | 10 → 10 | 1 POST |
| Exa, one citation redirect and nine other hosts | 48 → 70 | 15 → 22 | 11 → 11 | 1 GET, 1 POST |
| Exa, six citation redirects to distinct hosts and four other hosts | 98 → 120 | 35 → 42 | 16 → 11 | 6 GET, 1 POST |

HTTP counts stayed constant. A new redirect checks both episode control and
the worker's spending grant before another connection. Exa checks the grant
once per concurrent group of up to five distinct hosts, including a separate
group for returned redirect targets. The DNS column counts preflight calls.
Real TCP connections also resolve and pin a validated IP. No external network
or paid provider ran. The [worker test](../../backend/tests/hosted/test_source_access.py)
revokes access during the first response and observes no DNS lookup or GET
for the destination. Operators must separately verify the
[deployed network boundary](../../docs/operations/deployment.md#worker-network-policy).

## Release engine recheck

The [coordinator comparison](#combined-candidate) uses the original
[fixtures and budgets](#release-comparison-contract). The 60-minute brief
uses a short script and three-second speech fixture. For actual hour-long
audio, see the [hosted workload](hosted.md#full-hour-delivery). The
[recording replay](#repeated-recording-comparison) checks a retained episode
with full-size inputs. Both exclude external service latency.

### Speech delivery scaling

The scaling probe
keeps a 4,565-character fixture fixed and changes only the speech request
limit. Compare `84d57459` with `63a7acca` on separate clones of a clean
PostgreSQL template. The figures below cover rendering only. Each case also
prepares, writes, resumes and exports the episode. These runs used simulated
speech responses and real media processing.

| Request limit | Parts | Client SQL, before / after | Transactions, before / after | Render seconds, before / after |
| ---: | ---: | ---: | ---: | ---: |
| 6,000 | 3 | 505 / 388 | 98 / 75 | 3.66 / 3.31 |
| 610 | 8 | 1,168 / 836 | 228 / 165 | 6.97 / 6.58 |
| 256 | 31 | 4,212 / 2,891 | 826 / 579 | 24.92 / 21.97 |

The last row reports medians across three runs per revision. The other two
are single runs. The complete 31-part operation fell from 8,351 to 7,030
client statements. Rendering used 8,845 / 6,130 top-level PostgreSQL calls,
2,910 / 2,910 nested calls, 39,367 / 26,083 rows and 1,059,246 / 621,815
shared buffer hits. WAL was 982,857 / 966,918 bytes. Server execution took
3.29 / 2.48 seconds. Peak process RSS across the whole case was 1,139 /
1,048 decimal MB. Both versions read 93,237,969 bytes and published
26,697,609 bytes during rendering. Each part and the exported master matched
its counterpart. Completed resume used four statements and no new speech call.

The renderer validates a bounded group of inputs and publishes related records
together. At `a051616c` the 31-part case needed only 2,674 statements and
517 transactions, but a crash during decoding could lose parsed usage.
The selected version commits the supplier's usage before FFmpeg starts.
[Publication tests](../../backend/tests/test_audio_publication.py) interrupt
both a rolled-back write and the acknowledgement of a committed result.
Neither case resubmits speech.

The opt-in budget
allows 160 statements plus 100 per part and 30 transactions plus 20 per
part during rendering. It checks repeated reads within each transaction
and the four-statement completed resume separately. The budgets leave some
headroom at each measured size. The earlier renderer exceeds both limits
at all three sizes.

### Combined candidate

Repeating the handoff cases with the updated renderer, research receipts
and authorization checks gave the following results. The regular hosted
queue has its own [mixed workload](hosted.md#mixed-workload). These
comparisons cover the shared engine. Each case ran once in a fresh process.

| Follow-ups | Statements through resume | Transactions through resume | Checkpoints | SQL including export and append control | PostgreSQL top-level / nested |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 3,309 | 684 | 102 | 4,143 | 6,070 / 3,168 |
| 1 | 4,138 | 880 | 112 | 5,012 | 7,339 / 4,067 |
| 2 | 4,920 | 1,069 | 119 | 5,834 | 8,544 / 5,002 |
| 4 | 6,446 | 1,439 | 131 | 7,440 | 10,900 / 7,027 |

The original [release comparison](#release-comparison-contract) required
4,804 and 10,416 statements at the endpoints. The average incremental
cost is now 784 statements across four returns. Both endpoint controls
remained at four statements. No identical read repeated in a transaction
through resume. The number of model calls, their exact counts, tool calls
and speech submissions stayed fixed. With 1, 8 and 32 documents, the separate
document cases used 4,006 / 4,563 / 6,619 client statements and 833 / 959 /
1,421 transactions including export and two completed resumes.

Repeating both endpoints with a prior episode, 4,288 runtime records and
4,227 invocation events gave the same per-phase statement counts, transaction
counts, provider calls and master digests as the clean runs.

### Repeated recording comparison

The [recording replay](#retained-episode) ran in both orders, starting with
`e1072b61` in the first pair and `eb975e87` in the second. Each restored the
same admission. All four runs matched on 53 documents, 28 research exchanges,
84 model requests and their exact counts, two speech responses, review
evidence, usage, accepted script and WAV. The table includes export and
completed resume. The separate cold read cost 13 and 12 statements.

| Measure | Original | Intermediate (`eb975e87`) |
| --- | ---: | ---: |
| Client statements | 13,949 | 10,038 |
| Writing / audio / export | 11,942 / 431 / 1,523 | 8,695 / 299 / 1,008 |
| Transactions | 2,556 | 2,331 |
| Top-level / nested statements | 19,687 / 40,268 | 15,305 / 23,792 |
| Top-level rows | 90,027 | 74,443 |
| Shared buffer hits, millions | 7.10 / 7.10 | 4.15 / 4.14 |
| WAL, decimal MB | 80.48 / 80.43 | 80.88 / 80.31 |
| Server execution, seconds | 12.77 / 9.30 | 8.59 / 6.70 |
| Elapsed, seconds | 349.64 / 248.17 | 332.58 / 236.38 |
| Peak RSS, decimal MB | 1,328 / 1,076 | 1,022 / 1,337 |

SQL fell 28% and elapsed time fell about 5% within each pair. The timings
vary substantially between pairs. There is no consistent memory or WAL gain.
Writing still dominates. These are local replay times with recorded replies.

The probe calls the coordinator and exporter independently. The original
kept decoded text for the process lifetime. Closing each operation now costs
53 additional reads on independent export (652 streams, 678,734,804 bytes
total). Comparing `ea60ed01` and `3c0dad7e` through `episode_cli.operate`
confirmed the cost came from reopening 53 files in the immediate export.
Sharing verified files only for that invocation restored the original 599
streams and 675,112,148 bytes. Access is rechecked independently of file
reuse. The CLI at `63a7acca` used 10,039 statements and 2,332 transactions
including its initial state check. All variants published 379,061,814 bytes.

### Reading one source

Two costs were easy to miss in aggregate SQL totals. Constructing a list of
sources for a research section opened each article to learn its character
count. Later, a request for a single passage loaded the bindings of every
prepared document. Both also affected editorial replay.

At `92d772c2`, whole-source ranges stay open until a requested page needs
the Unicode offsets. On a section of 512 documents, a six-result first
page resolved six lengths instead of 512. The indexed page sliced 1,680
characters instead of 34,800. All 176 results matched across different
queries, offsets, scopes and sizes. A first read can still stream the entire
selected blob to verify its checksum.

At `07855dad`, passage reads authorize the complete run before resolving
the selected binding. Withdrawing another input still blocks the run.
Three interleaved pairs used PostgreSQL, the local object store, one
research report and 1–128 articles. Each case read the original and the
report independently, once cold and four times warm. All 120 paired
responses and object counts matched. A cold read opened one object. Warm
reads opened none. The [regressions](../../backend/tests/test_source_section_reads.py)
also cover index restoration and access withdrawal.

| Articles | SQL before / after | Bindings before / after | Median warm article ms | Median warm report ms |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 3 / 2 | 2 / 1 | 4.38 / 4.20 | 2.78 / 1.33 |
| 8 | 3 / 2 | 9 / 1 | 2.49 / 0.96 | 2.62 / 0.93 |
| 64 | 4 / 2 | 65 / 1 | 8.01 / 1.82 | 7.71 / 1.89 |
| 128 | 5 / 2 | 129 / 1 | 14.34 / 3.10 | 14.67 / 2.80 |

Each read used one transaction. These measurements exclude a live index
check and remote storage. Remote I/O still ends the permission snapshot,
so a fresh authorization can add queries.

### Cost before changing operation boundaries

The [retained episode](#retained-episode) used the same database snapshot
and recorded responses throughout. The table counts client statements.
Each row assigns a query to one phase, including writes and locks.

| Phase | Original (`e1072b61`) | Before source changes (`17560fa5`) | `07855dad` |
| --- | ---: | ---: | ---: |
| Preparation and setup | 49 | 32 | 32 |
| Bind the run and prepare search | 2,619 | 1,908 | 1,804 |
| Plan and review the plan | 3,616 | 2,542 | 2,490 |
| Write, review and revise | 5,517 | 4,139 | 4,017 |
| Other writing work | 190 | 106 | 106 |
| Audio | 431 | 299 | 299 |
| Export | 1,523 | 1,008 | 1,008 |
| Resume a completed episode | 4 | 4 | 4 |
| Total | 13,949 | 10,038 | 9,760 |
| Transactions | 2,556 | 2,331 | 2,279 |

Aggregate improvements had hidden a regression. The number of queries from
measuring document lengths had risen from 104 to 210. That change made
none. The remaining search preparation cost includes building the initial
index. Each embedding batch needs fresh authorization and a durable cursor.
No database transaction spans inference.

The command-line run used 9,761 statements and 2,280 transactions. Its extra
transaction checks the initial state. It read all 53 source files once
during writing and none on export. Total object traffic matched the original
599 streams, 675,112,148 bytes read and 379,061,814 bytes published.

Two comparisons in opposite orders gave identical counts at each revision
and reproduced the native requests, counts, evidence, charges, script and WAV.
The second pair was slower still. Direct replay took 542.15 and 493.61 seconds
at `17560fa5`, 565.50 and 771.18 seconds at `07855dad`. The machine was under
variable load, including during local inference. The results provide no
evidence of an end-to-end speedup. Statement counts improved by 30% against
the original, well short of a tenfold reduction.

At `07855dad`, private checkpoint publication alone used 3,339 statements
for 358 entries. Storing the 84 count intents, 84 combined count receipts
and submit intents, and 84 provider observations used 2,520. Building the
index cost 1,802 statements, including 52 document starts and 208 batches.
Serving 69 source tools added 744 statements. Script export accounted for
835 of the 1,008 export statements. These call sites define the next
comparison. Count client statements, transactions, server calls and rows
separately to detect work moved behind one client request.
