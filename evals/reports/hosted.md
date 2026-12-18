# Hosted backend qualification

Start with one API process and one worker. The worker has one episode slot,
one independent preview slot and one slot for acceptance and due research polls.
Keep the API and worker near PostgreSQL and private storage. Increase replicas only after measuring
queue delay, memory and database usage under real traffic. See the
[deployment guide](../../docs/podcast-production/hosted-deployment.md),
[browser contract](../../docs/podcast-production/hosted-api.md) and
[engine measurements](operations.md#release-comparison-contract).

These are local December 2026 measurements. External identity, research, model,
speech and recognition providers used fixtures. No billable calls, public
infrastructure, real payment events or customer traffic participated.

## Simplified architecture

Compared `7bf878a2` (before the simplification), `c4d44814` (single queue
and direct writing steps) and `b09e2a50` (no evaluator split, no source
withdrawals, flat per-record access, current writing path only) on local
PostgreSQL 17 with fixture providers. Counts are client SQL statements and
transactions on all engines during each test body; seconds are wall time.

| Workload | 7bf878a2 | c4d44814 | b09e2a50 |
| --- | ---: | ---: | ---: |
| Hosted order to acceptance | 853 / 308 / 4.2 s | 718 / 278 / 4.3 s | 719 / 277 / 4.2 s |
| Web episode, read, play, download | 2,056 / 640 / 9.5 s | 1,624 / 620 / 8.3 s | 1,485 / 619 / 7.5 s |
| Hour episode, four research handoffs | 1,885 / 710 / 3.7 s | 1,742 / 660 / 3.1 s | 1,730 / 659 / 2.9 s |
| Research workflow with sources | 894 / 283 / 2.1 s | 853 / 261 / 1.5 s | 723 / 260 / 1.2 s |
| Topic to reviewed audio and export | 713 / 245 / 2.4 s | 645 / 222 / 1.8 s | 661 / 221 / 1.7 s |

Removing remote token counts accounts for most of the first drop (17 count
requests and their transactions per order). Flat per-record access mostly
helps reads of source-backed records; the hosted order already skipped
membership lookups inside a workspace. The full test suite runs in 5.5
minutes instead of 18-25; most of that change comes from deleting tests of
removed behavior, not from faster code. Real provider latency, object storage
and concurrent traffic were not measured.

## Direct writing steps

Compared the previous coordinator at `7bf878a2` with migration 0069 on PostgreSQL
17. The application now writes role, turn and operation amounts with SQLAlchemy.
Removing the coordinator, change log and trigger also removes the ability to
rebuild current state by replaying the technical archive. Backups must include
the state and usage tables.

All eight offline runs produced byte-identical masters. Provider and search
call counts and object byte totals matched in all pairs. The hosted order
used 20 HTTP requests, 4 worker deliveries, 17 counts, 17 model submissions,
one research submission and poll, one speech submission and one recognition.
The worker read 3,120,617 object bytes and published 1,691,884. The hosted
test took 5.15 s before and 5.25 s after. Peak RSS was 239 and 243 MiB.

| Fixture | SQL calls | Transactions | Peak RSS, MiB | Object bytes read / published |
| --- | ---: | ---: | ---: | ---: |
| Hosted order | 853 → 852 | 308 → 307 | 239 → 243 | 3,120,617 / 1,691,884 |
| 1 document | 713 → 712 | 243 → 242 | 182 → 185 | 2,395,685 / 1,361,842 |
| 8 documents | 755 → 754 | 272 → 271 | 178 → 192 | 2,465,279 / 1,396,135 |
| 32 documents | 1,071 → 1,070 | 420 → 419 | 187 → 195 | 2,704,787 / 1,513,975 |
| 0 handoffs | 760 → 759 | 268 → 267 | 187 → 223 | 2,397,897 / 1,361,576 |
| 1 handoff | 1,116 → 1,113 | 392 → 390 | 222 → 219 | 2,420,487 / 1,367,205 |
| 2 handoffs | 1,419 → 1,414 | 503 → 500 | 216 → 229 | 2,441,683 / 1,372,834 |
| 4 handoffs | 2,018 → 2,010 | 717 → 712 | 216 → 227 | 2,483,833 / 1,384,092 |

All four completed handoff resumes used four statements. Summed application
phases at four handoffs took 5.18 s and 5.40 s, excluding the server statistics
probe. Single runs show mixed timings and higher memory in most cases. They
support result preservation and simpler ownership. They establish no speedup
or multi-worker capacity. No live provider or cloud storage latency was measured.

## Provider limits and production ownership

Compared `62b68fc2` with `6ad58e96` using PostgreSQL 17.
Admission pins dollar ceilings. Dispatch reads the live operator switch and
checks the initiating member and delivery while saving the native intent.
Migration 0068 removes the duplicate request registry and unread outbox.
The render manifest owns the recognition budget across master and retakes.
The research job allowance bounds distinct research assignments. Variable
provider charges for deep research still have no guaranteed dollar ceiling.

| Complete workload | Client SQL | Transactions | Server execution ms | Seconds | Peak RSS MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Editor order | 876 → 853 | 316 → 308 | 260 → 236 | 5.967 → 5.005 | 243 → 242 |
| Four research follow-ups | 2,039 → 2,018 | 734 → 717 | 469 → 458 | 5.357 → 5.056 | 218 → 219 |

The table shows medians of three interleaved pairs per workload. The [editor order](../../backend/tests/hosted/test_order_lifecycle.py)
includes 20 HTTP requests, four deliveries and a verified download.
Both versions made 17 counts, 17 generations, a research submission and poll,
one synthesis and one recognition. Object reads fell from 3,120,696 to 3,120,617
bytes and writes from 1,691,963 to 1,691,884. Each comparison produced
the same master hash.

The [four follow-ups](../../backend/benchmarks/test_episode_handoffs.py) include
export and a completed resume. Both versions used 25 counts, 25 generations,
16 tool calls, one research job, four Exa submissions and polls, five content
lookups and one synthesis. Reads and writes remained 2,483,833 and 1,384,092
bytes. Completed resume used four queries and repeated no provider work.
The seconds column sums the measured phases for this workload. The outer
timer also includes [server statistics snapshots](../../backend/benchmarks/episode_sql.py)
between phases. Its median was 14.1 → 13.67 seconds.

Single runs with 1, 8 and 32 documents went from 723, 765 and 1,081 SQL calls
to 713, 755 and 1,071. With 32 documents the process peaked at 187 MiB on
both versions and read 2,704,787 bytes. With 0, 1, 2 and 4 follow-ups the
first runs went from 770, 1,129, 1,435 and 2,039 calls to 760, 1,116, 1,419
and 2,018. There is no material change to growth with history.

Python function tracing during the editor order counted 142 distinct runtime
files before and 144 after. The old order used 121 files under evaluation.
The new order used 90 editorial files, 28 recording files and five request builders.
Both orders used 21 model files. No laboratory code ran in the new order.
The [import test](../../backend/tests/test_architecture.py) also checks indirect
dependencies. This separates owners but leaves the private execution journal,
input projections and access graph in production.

The first comparison before the audio changes had an editor order median of
4.978 → 5.978 seconds. The final comparison reversed direction. With three
pairs and overlapping ranges, these data do not establish a speedup.
The first four-follow-up run took 9.241 → 15.184 seconds including measurement,
with 5.148 → 5.184 seconds inside the phases.

Two worker processes completed two independent orders with 3.01 seconds
of production overlap. Sampling found up to 10 database sessions including
the API, two active queries and zero lock waits. This checks concurrent
progress only. Sustained traffic and real provider latency remain untested.

## Production handoffs after 6d3d4047

Compared `6d3d4047` with `b23e367d` on local PostgreSQL 17. The
[editor order](../../backend/tests/hosted/test_order_lifecycle.py) covers
20 HTTP calls and four jobs from sign-in through accepted download. Each
database received one warm-up order. The next four orders per version ran
in alternating pairs. The first row shows their medians. Each other row
compares one complete episode including export and completed resume.

| Operation | Client SQL | Transactions | Server execution ms | Seconds | Peak RSS MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Editor order | 982 → 876 | 329 → 316 | 229 → 222 | 5.657 → 5.650 | 231 → 236 |
| 1 document | 757 → 723 | 250 → 248 | 226 → 203 | 3.10 → 2.99 | 174 → 177 |
| 8 documents | 811 → 765 | 291 → 277 | 266 → 245 | 3.34 → 3.09 | 179 → 176 |
| 32 documents | 1,165 → 1,081 | 479 → 425 | 389 → 352 | 4.38 → 4.16 | 187 → 185 |
| 0 research returns | 803 → 770 | 274 → 273 | 303 → 251 | 7.23 → 6.78 | 219 → 225 |
| 1 research return | 1,157 → 1,129 | 401 → 400 | 291 → 279 | 7.35 → 6.91 | 225 → 215 |
| 2 research returns | 1,461 → 1,435 | 515 → 514 | 311 → 306 | 8.19 → 7.68 | 217 → 218 |
| 4 research returns | 2,061 → 2,039 | 735 → 734 | 368 → 369 | 9.42 → 10.06 | 220 → 216 |

**Decision.** Keep the smaller number of round trips and the atomic recognition
result. The 34 hosted count and submit writes each check the delivery in
the same SQL statement. Committed
runtime outputs can pass between stages after fresh authorization. Recognition
passes request and response bytes directly to the next step on a fresh run.
Recovery and explicit retries can reopen the stored bytes. The order read
3,281,875 → 3,120,696 bytes and published 1,691,963 in both versions. Median
top-level PostgreSQL calls fell from 1,810.5 to 1,679 and buffer hits from
72,332 to 65,878. Nested calls stayed near 1,955 and WAL near 2.28 MB.

**Timing.** End-to-end time was flat. The main production job took
2.990 → 3.078 s. Fresh order pairs also varied in both directions
(5.816 → 6.790 and 4.872 → 4.666 s). Four research returns still require
over 2,000 statements and the measured run took longer. Each additional
return reopens the run and checks the new sources. The editor order alone
does not measure this cost.

**Controls.** Master hashes and provider calls matched. With 32 documents
the worker fetched 32 URLs, made 17 count and generation pairs and 10 tool
calls. Four research returns used 25 pairs, four research submissions,
four polls and five contents calls. Completed resume used four statements.
Tests covered revocation after count, withdrawal before a queued download,
rollback and recovery after a saved recognition receipt. Two worker processes
delivered separate orders with 3.12 s of overlap, one synthesis and one
recognition each. Sampling every 100 ms saw up to ten sessions including
the API, two active queries and no lock waits. Remote latency, sustained
load and the retained 53-document run remain unverified.

## Source receipts and first ranked result after 2e971db1

Compared `2e971db1` with `cfde12b9` on fresh PostgreSQL 17 databases. The
[document fixture](../../backend/benchmarks/test_episode_operation_scaling.py)
includes export and completed resume. The editor order includes 20 HTTP
requests and four jobs. Each row shows one pair.

| Operation | Client SQL | Transactions | PostgreSQL execution ms | Seconds | Peak RSS MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Editor order | 985 → 982 | 329 | 270 → 230 | 5.66 → 4.70 | 239 → 241 |
| 1 document | 760 → 757 | 250 | 284 → 218 | 3.83 → 2.92 | 171 → 181 |
| 8 documents | 820 → 811 | 291 | 316 → 232 | 4.20 → 3.15 | 176 → 184 |
| 32 documents | 1,204 → 1,165 | 479 | 403 → 410 | 4.71 → 4.75 | 184 → 196 |
| 32 staggered downloads | 1,413 → 1,317 | 555 | 350 → 354 | 4.58 → 4.66 | 192 → 192 |
| 32 documents with ranked search | 1,241 → 1,202 | 500 | 390 → 365 | 8.01 → 7.39 | 1,067 → 961 |

**Receipts.** Reading journal parents, direct policy metadata and byte bindings
together cut the cost of persisting an independent original and its extraction
from 11 to 8 statements. Each publication still checks current access. Tests
withdraw the original or its policy during extraction and verify that no text
or result is published. The staggered pair above committed all 32 originals
separately. Top-level server calls fell from 2,597 to 2,501, rows from 13,996
to 13,864 and buffer hits from 161,842 to 161,233. Nested calls stayed at
5,159 and WAL near 4.11 MB. A repeat with one shared commit took 4.67 → 4.73 s
and 1,413 → 1,309 statements. Keep the smaller number of round trips. Both
local staggered runs were slightly slower.

**Search.** Reusing the encoder tokenizer removed 0.31–0.43 s of initialization
in the final pairs. The first result after opening the corpus took 3.44 → 3.30
and 3.59 → 3.04 s. Complete episodes took 7.68 → 7.64 and 8.01 → 7.39 s.
Earlier tokenizer-only pairs took 10.77 → 9.73 and 9.70 → 8.55 s. Offsets,
embedding bytes, reranker scores and results matched. Peak RSS varied in
both directions. The first query still loads both networks in a fresh process.

**Controls.** WAV hashes and provider call counts matched. The 32-download
case kept 32 fetches, 17 count and generation pairs, 10 tool calls, 2,704,787
bytes read and 1,513,975 published. Ranked search read 2,752,425 bytes.
Two workers delivered both orders with 3.07 s of overlap. Sampling every
100 ms found up to ten database sessions including the API, two active queries
and no lock waits. Remote services and sustained load remain unmeasured.
The retained 53-document episode still lacks its pre-writing database dump.

## Documents and research returns after 887ef715

The [document case](../../backend/benchmarks/test_episode_operation_scaling.py)
grew by 444 application statements from one to 32 documents, down from 729.
With staggered downloads it grew by 653. The [research case](../../backend/benchmarks/test_episode_handoffs.py)
added 913 statements from one to four returns, down from 1,004. Of the 913,
420 covered research and source intake, 409 covered writing and tool execution,
30 covered research export and 54 covered other work.

| Complete operation | Application SQL | Transactions | PostgreSQL execution ms | Seconds | Peak RSS MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Editor order | 1,004 → 985 | 336 → 329 | 282 → 237 | 8.73 → 5.55 | 1,037 → 243 |
| 1 document | 779 → 760 | 258 → 250 | 261 → 255 | 5.55 → 3.37 | 980 → 173 |
| 8 documents | 909 → 820 | 319 → 291 | 344 → 240 | 6.98 → 3.26 | 910 → 185 |
| 32 documents | 1,508 → 1,204 | 571 → 479 | 450 → 393 | 9.21 → 4.50 | 1,028 → 187 |
| 32 staggered downloads | 1,508 → 1,413 | 571 → 555 | 436 → 422 | 8.91 → 5.27 | 985 → 194 |
| 32 documents with ranked search | 1,518 → 1,241 | 578 → 500 | 428 → 439 | 9.58 → 9.93 | 1,085 → 1,075 |
| 0 returns | 825 → 806 | 282 → 274 | 259 → 258 | 7.39 → 5.68 | 1,004 → 204 |
| 1 return | 1,212 → 1,163 | 418 → 401 | 287 → 287 | 7.57 → 5.87 | 1,153 → 221 |
| 2 returns | 1,549 → 1,470 | 541 → 515 | 334 → 360 | 8.03 → 6.66 | 1,028 → 217 |
| 4 returns | 2,216 → 2,076 | 779 → 735 | 441 → 525 | 8.81 → 9.17 | 985 → 221 |

Each row pairs fresh processes on local PostgreSQL 17 with file storage and
offline providers. The editor order includes 20 HTTP requests and four worker
executions. Document and return cases include export and completed resume.
Repeats on four fresh databases in old, new, new, old order took 7.98, 4.43,
4.44 and 8.03 s for 32 documents and 10.90, 7.65, 8.61 and 11.24 s for four
returns. The first four-return pair was slower. Timing varies across runs.

**Storage and recovery.** Each download retains its original before extraction
and its extracted text before final publication. Three active downloads can
commit ready receipts together. Staggering the fixture by 18–96 ms produced
32 independent original commits instead of 13. Workers never wait for a slow
peer to fill a batch. A material request refers to the final acquisition
attempt. A child commission and its handoff commit together, as do each
report and its blob registration. Published bytes stayed at 1,513,975 for
32 documents and 1,384,092 for four returns. Reads fell from 2,752,425 to
2,704,787 and from 2,488,378 to 2,483,833 bytes respectively.

**Retrieval.** The writer starts local indexing on the first ranked query.
Direct reads, listings and resumed research still check current access.
Inserting one ranked lookup immediately after attaching the writer to the
corpus returned identical results. The first lookup itself took 0.56 → 4.93 s.
A second pair measured 3.36 → 3.72 s from opening the corpus through the
first result, including 0.40 → 3.71 s inside the lookup. Complete episodes
in that pair took 7.76 → 8.60 s. Both search pairs were slower. Keep the
change for runs that only read or list sources. A run that ranks documents
still needs the model and its memory. These small samples give no evidence of
a speedup for ranked retrieval.

**Verification.** Paired WAV hashes and provider counts matched. Four returns
used four submissions, four polls, five contents requests and 25 count and
generation pairs. Two worker processes overlapped production by 3.33 s and
delivered both recordings with 17 count and generation pairs apiece.
Sampling every 100 ms saw up to ten database sessions across the API and both
workers, two active queries and no lock waits. Live network latency, remote
storage and sustained load remain unmeasured.

## Role publication and input history after ac3af592

On local PostgreSQL 17 the [editor journey](../../backend/tests/hosted/test_order_lifecycle.py)
used 1,004 statements across 20 HTTP requests and four job executions. Of these,
388 came from evaluation outside audio, 233 from audio, 158 from research and 225
from the remaining API, job and access paths. Attribution gives priority to audio
and then research where call stacks overlap. The 51 saved statements all came
from evaluation. Additional research returns and documents still increase work.

| Operation | Application SQL | Transactions | Server execution ms | Wall seconds | Peak RSS MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Warm editor order | 1,055 → 1,004 | 344 → 336 | 230 → 206 | 4.800 → 4.272 | 1,092 → 1,112 |
| 1 document | 830 → 779 | 266 → 258 | 241 → 279 | 5.03 → 5.63 | 976 → 1,059 |
| 8 documents | 960 → 909 | 327 → 319 | 264 → 377 | 5.48 → 7.34 | 1,166 → 1,067 |
| 32 documents | 1,561 → 1,508 | 579 → 571 | 391 → 542 | 7.41 → 11.26 | 963 → 918 |
| 0 research returns | 876 → 825 | 290 → 282 | 304 → 234 | 6.08 → 5.47 | 1,003 → 1,282 |
| 1 return | 1,263 → 1,212 | 426 → 418 | 448 → 349 | 8.71 → 7.20 | 963 → 1,070 |
| 2 returns | 1,600 → 1,549 | 549 → 541 | 420 → 368 | 7.71 → 7.29 | 1,043 → 1,017 |
| 4 returns | 2,267 → 2,216 | 787 → 779 | 461 → 465 | 7.96 → 8.07 | 1,054 → 1,040 |

**Method and limits.** Four orders ran per database in new, old, old, new order.
Warm medians use runs 2–4 on each database. Production worker time was
2.893 → 2.651 s, including 0.634 → 0.568 s in SQL cursor calls. Top-level
PostgreSQL calls fell from about 1,913 to 1,845. A separate cold order took
7.57 → 8.44 s. Document and return rows are single complete runs with export
and resume. The first document runs slowed down. Repeating 32 documents on
four fresh databases in old, new, new, old order took 9.90, 8.14, 8.23 and
8.27 s. The same databases then ran one and eight documents in new, old, old,
new order. One document took 5.87–6.36 s before and 5.32–6.36 s after. Eight
took 6.21–6.54 s before and 5.94–6.88 s after. This sample does not establish
a general speedup. Remote PostgreSQL, object storage, live providers and the
retained 53-document case remain untested.

**Decision.** Keep the physical receipt durable before interpreting content.
Publish the logical reply with the role result or rejection. A simulated crash
before publication resumed from the paid turns. The editor order now writes
85 journal entries instead of 93. Of these, 51 protect counting and submission,
24 prepare or finish roles and 10 record tool results. Exact local references
can use the same transaction's live input decision. Nine generations retained
33 typed roots instead of 248 copies. Root JSON took 4,894 instead of 38,015
bytes before compression. An upgrade and downgrade reproduced all 36 cumulative
manifests and their identities across four complete orders.

All paired runs matched WAV hashes and provider calls. The editor journey
returned 440,074 HTTP bytes, read 3,281,875 object bytes and published 1,691,963.
At 32 documents object reads and publications stayed at 2,752,425 and 1,513,975
bytes respectively. Completed resume used four statements in every return case.
Two worker processes overlapped for 5.96 s. Each order made 17 counts, 17 model
submissions, one research submission and poll, one synthesis and one transcription.
Sampling every 100 ms observed up to ten sessions across the API and both workers,
two active queries and no lock waits.

## One order and document growth after 59de0178

PostgreSQL 17, local files and offline providers. The [editor journey](../../backend/tests/hosted/test_order_lifecycle.py) includes sign-in, member grant, duplicate submissions, research, production, playback, acceptance and download. Four fresh databases ran four orders each, in new, old, old, new version order. Warm rows use the median of orders 2–4 across the two databases per version. [Document](../../backend/benchmarks/test_episode_operation_scaling.py) and [return](../../backend/benchmarks/test_episode_handoffs.py) rows are single complete operations including export and completed resume, in matched sequences per version.

| Operation | Application SQL | Transactions | PostgreSQL top-level calls | Server execution ms | Wall seconds | Peak RSS MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Warm editor order | 1,130 → 1,055 | 389 → 344 | 2,077 → 1,912 | 208 → 222 | 4.253 → 4.263 | 1,063 → 1,025 |
| 1 document | 905 → 830 | 311 → 266 | 1,605 → 1,440 | 214 → 232 | 4.64 → 4.88 | 1,257 → 1,224 |
| 8 documents | 1,143 → 960 | 388 → 327 | 1,983 → 1,692 | 279 → 249 | 5.65 → 5.59 | 1,117 → 877 |
| 32 documents | 2,064 → 1,561 | 687 → 579 | 3,452 → 2,789 | 441 → 382 | 8.26 → 7.41 | 1,196 → 1,099 |
| 0 returns | 946 → 876 | 333 → 290 | 1,704 → 1,548 | 223 → 244 | 5.08 → 5.51 | 1,210 → 1,156 |
| 1 return | 1,308 → 1,263 | 462 → 426 | 2,312 → 2,195 | 296 → 272 | 5.83 → 5.99 | 1,289 → 1,006 |
| 2 returns | 1,652 → 1,600 | 589 → 549 | 3,014 → 2,763 | 353 → 329 | 6.55 → 6.6 | 1,145 → 1,155 |
| 4 returns | 2,332 → 2,266 | 835 → 787 | 4,037 → 4,144 | 421 → 407 | 7.33 → 7.18 | 1,244 → 1,310 |

**Decision.** Share registration and final publication across up to ten URLs. Three downloads can proceed at once. A download and its extraction each retain their own durable receipt. A failed metadata commit can retry the whole window without either external operation. The 32-document test retained 32 fetches, 17 counts, 17 submissions, 10 tool calls, 2,752,425 bytes read and 1,513,975 published. An intermediate run with only shared registration used 1,869 statements. Shared publication eliminated 308 more.

For new runs the locked manifest supplies the stage configuration once. Attempt insertion checks the bound generation inputs. The checkpoint returns the committed attempt and usage. Generation and evaluation keep separate bindings because private evaluation data cannot authorize model input. Resume still reads the archive. The production delivery used 876 → 801 statements in 302 → 257 transactions. A call-stack sample of the full 1,055 identified 456 statements in writing, 233 in audio, 159 in research and 207 elsewhere. This includes 93 durable execution appends. Profile and prompt bindings add work to the nine input-set writes, whose median WAL grew from 145 to 207 kB. Median total WAL grew from 2.21 to 2.33 MB and shared buffer hits fell from 75,838 to 73,954.

SQLAlchemy statement counts exclude driver health probes. A separate cold-order trace counted 385 → 4 such probes, about 18 → 1 ms locally. The pool now probes after a gap or socket activity, and SQLAlchemy replaces disconnected sessions. A connection can still fail during use. The database helper reuses up to 256 parsed SQL shapes. Bound parameters, access decisions and query results stay local.

**Limits.** Warm production worker time was 2.734 → 2.619 s, including 0.650 → 0.610 s in SQL cursor execution. Overall warm time was flat. The two cold orders took 6.29–7.27 s before and 7.44–7.60 s after. Server execution rose for the warm order and some small cases. No general latency or throughput improvement is established. Wall time includes scheduling, cold model initialization and FFmpeg. One earlier instrumented run hit the 45 s worker wait under high host load. The 16 final orders completed. The live providers, remote PostgreSQL, S3 and the full retained 53-document case remain unmeasured.

All compared orders retained their WAV hashes and provider counts. Each editor order made 20 HTTP requests (440,074 response bytes), 17 counts, 17 model submissions, one research submission and poll, one synthesis and one transcription. It read 3,281,875 object bytes and published 1,691,963. Two worker processes completed independent orders with 5.73 s overlap. Sampling every 100 ms observed up to ten database sessions including the API, two active queries and no lock waits.

## Research return and checkpoint costs

Compared with `938f6991` on PostgreSQL 17. Each series starts on a migrated database and runs its cases in the same order. The editor order covers sign-in through download, while the [return fixture](../../backend/benchmarks/test_episode_handoffs.py) includes setup, HTTP preparation, production, completed resume, export and an unrelated revision. The [document fixture](../../backend/benchmarks/test_episode_operation_scaling.py) holds writing and audio turns constant.

| Case | Application SQL | Transactions | PostgreSQL top-level calls | Shared buffer hits | PostgreSQL execution ms | Peak RSS MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Editor order | 1,173 → 1,130 | 389 | 2,126 → 2,092 | 71,248 → 70,208 | 289 → 501 | 1,065 → 1,063 |
| 0 returns | 990 → 946 | 333 | 1,748 → 1,704 | 71,154 → 69,836 | 256 → 363 | 1,088 → 1,086 |
| 1 return | 1,435 → 1,308 | 480 → 462 | 2,475 → 2,312 | 91,352 → 90,876 | 297 → 713 | 1,240 → 967 |
| 2 returns | 1,862 → 1,652 | 625 → 589 | 3,177 → 3,048 | 121,918 → 99,980 | 416 → 794 | 941 → 1,068 |
| 4 returns | 2,708 → 2,332 | 907 → 835 | 4,756 → 4,038 | 167,133 → 178,650 | 550 → 1,465 | 1,044 → 867 |
| 1 document | 943 → 905 | 311 | 1,643 → 1,605 | 70,734 → 75,183 | 273 → 462 | 1,192 → 1,155 |
| 8 documents | 1,188 → 1,143 | 388 | 2,028 → 1,983 | 98,991 → 114,817 | 326 → 666 | 1,035 → 1,042 |
| 32 documents | 2,142 → 2,064 | 687 | 3,530 → 3,471 | 182,096 → 186,913 | 440 → 906 | 995 → 1,166 |

The [budget](../../backend/benchmarks/episode_operation_probe.py) covers both the full operation and intermediate returns. With four returns, intermediate runs went from 406–412 statements to 323–329. Completed resume still took four statements. The editor production delivery went from 915 to 876 statements with no reduction in transaction count for the order.

Timing regressed in the table. Reversing the editor pair gave 1,021 → 597 ms of PostgreSQL execution. Even the same statements with identical call counts varied from 130 → 200 ms and 410 → 235 ms across those two pairs. A fresh isolated four-return pair took 19.29 → 22.83 seconds overall and 873 → 980 ms inside PostgreSQL. Fewer round trips have not demonstrated an end-to-end speedup.

The return path loads the request, result and material inheritance together under the material lock. Resume recovers a bounded set of archive references from the event index. The locked checkpoint checks parent generations and newly private hashes. Each new read still checks current membership, withdrawal and byte restrictions.

The four-return fixture kept 25 counts, 25 model submissions, 16 tool calls, four Exa submissions, four polls and five contents calls. It read 2,488,378 bytes and published 1,384,092. The editor order kept 20 HTTP calls, 17 counts and submissions each, one research submission and poll, one synthesis and one transcription. It read 3,281,875 bytes and published 1,691,963. All matched runs produced identical WAV hashes and provider call counts. Two local workers completed separate orders with 12.3 seconds of overlap. Sampling every 100 ms observed at most 10 sessions including the API, two active queries and no lock waits.

A separate worker profile attributed 1.46 s of 7.69 s to SQL cursor execution, and sampled roughly 2.45 s in FFmpeg processes. Five audio stages ran the same two version commands. After the SQL series above, version lookup started reusing successful banners for the same executable identity. The final editor pair ran 10 → 2 version commands (0.81 → 0.16 s), with all 17 other subprocesses retained. The main worker took 10.74 → 7.18 s including 2.06 → 1.43 s in cursor execution. Local scheduling also affected the unchanged work. Only the removed version commands have a direct measured saving here.

Discarding immutable graph reuse reduced statements but increased shared buffer hits on the same editor order. Retain the bounded graph and probe edges by parent. On a populated database a 31-node read fell from 1,036 to 877 shared buffer hits after removing a repeated full edge scan. Timing and RSS varied with local load. No production latency claim. The 53-document retained replay still lacks its admission dump.

## Publication with multiple sources

Compared with `5809d3c7`, the [editor order](../../backend/tests/hosted/test_order_lifecycle.py) went from 1,281 to 1,173 application statements and 409 to 389 transactions. Production accounted for 915 of the remaining statements. With the same 20 HTTP calls and provider counts the final WAV hash matched. The store read 3,289,148 → 3,281,875 bytes and published 1,691,963 in both runs. Two worker processes also finished two orders with 7.25 seconds of overlap, at most 10 sampled database sessions including the API, two active queries and no observed lock waits.

The hosted pair on fresh databases recorded 2,364 → 2,124 PostgreSQL top-level calls, 1,988 → 1,987 nested calls, 177,802 → 71,309 shared block hits, 2,177,471 → 2,175,158 WAL bytes and 321 → 243 ms of top-level execution. Test time was 9.00 → 8.18 s and peak RSS rose from 991 to 1,122 MiB. The preceding pairs below were slower. No consistent latency or memory improvement is established.

[Document scaling](../../backend/benchmarks/test_episode_operation_scaling.py) used two databases cloned from one empty migrated database, each running 32, 1 and 8 documents in that order. [Research returns](../../backend/benchmarks/test_episode_handoffs.py) used separate databases and included HTTP preparation and the unrelated history control. All cases include export and completed resume. The WAV hashes, provider and search counts matched within each pair. Each document case made one fetch per source, 17 counts, 17 model submissions, 10 tool calls, one research request and one synthesis. The document tests omit the hosted queue and browser flow.

| Case | Client SQL | Transactions | PostgreSQL calls | Buffer hits | SQL ms | Peak MiB | Bytes read | Bytes published | Elapsed s | WAL bytes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 document | 991 → 943 | 311 | 1,760 → 1,643 | 80,053 → 70,734 | 282 → 273 | 1,234 → 1,192 | 2,395,685 | 1,361,842 | 5.8 → 6.18 | 2,086,385 → 2,078,646 |
| 8 documents | 1,299 → 1,188 | 388 | 2,208 → 2,028 | 113,633 → 98,991 | 312 → 326 | 967 → 1,035 | 2,476,031 | 1,396,135 | 6.49 → 7.07 | 2,624,065 → 2,762,319 |
| 32 documents | 2,472 → 2,142 | 687 | 3,943 → 3,530 | 235,331 → 182,096 | 517 → 440 | 1,224 → 995 | 2,752,425 | 1,513,975 | 10.04 → 8.52 | 4,518,547 → 4,519,339 |
| 0 returns | 1,040 → 990 | 333 | 1,867 → 1,748 | 107,936 → 71,154 | 848 → 256 | 960 → 1,088 | 2,397,897 | 1,361,576 | 17.24 → 8.17 | 2,172,852 → 2,174,793 |
| 1 return | 1,497 → 1,435 | 480 | 2,606 → 2,475 | 97,086 → 91,352 | 924 → 297 | 1,044 → 1,240 | 2,420,487 | 1,367,205 | 18.52 → 8.29 | 2,462,689 → 2,541,359 |
| 2 returns | 1,937 → 1,862 | 625 | 3,440 → 3,177 | 158,330 → 121,918 | 1,399 → 416 | 912 → 941 | 2,443,198 | 1,372,834 | 25.18 → 10.09 | 2,680,801 → 2,770,458 |
| 4 returns | 2,810 → 2,708 | 907 | 5,030 → 4,756 | 273,318 → 167,133 | 2,292 → 550 | 994 → 1,044 | 2,488,378 | 1,384,092 | 29.68 → 12.11 | 3,213,824 → 3,207,845 |

Publication loads the receipt and its parents together. Byte checks use the locked registration rows in the same transaction. Each page writes independent relations and outbox events together after their parents. The project version advances once by the number of inserted revisions. Replay leaves both the version and events unchanged. Original and extracted bytes keep separate recovery points.

An exploratory run on a reused database gave 2,450 → 2,143 statements for 32 documents, with buffer hits rising from 276,435 to 453,172. The largest increase was in project-locking statements. The table uses matched initial database states. Plans and buffer costs on a long-lived deployment remain unqualified.

Across 1 to 32 documents, the average extra cost fell from 47.8 to 38.7 statements per source. The [probe](../../backend/benchmarks/episode_operation_probe.py) checks document budgets with `--episode-check-budgets`. Completed handoff resume still costs four statements. This earlier version averaged about 430 statements per additional research return. The 53-document retained replay lacks the admission dump in this checkout. These fixture tests do not establish production throughput.

## Runtime dependencies, worker claims and audio receipts

Two consecutive [editor orders](../../backend/tests/hosted/test_order_lifecycle.py) used separate fresh PostgreSQL 17 databases, Procrastinate and local files. Both served 20 HTTP requests, submitted and polled research once, counted and submitted 17 model requests and ran speech synthesis and recognition once. Both published 22 objects totalling 1,691,963 bytes and produced the same 432,102-byte WAV.

| Measurement | 5809d3c7 | Revised |
| --- | ---: | ---: |
| Application SQL statements | 1,281 | 1,191 |
| Transactions | 409 | 389 |
| Object bytes read | 3,289,148 | 3,281,875 |
| PostgreSQL top-level calls | 2,371 | 2,158 |
| Nested calls | 1,994 | 1,998 |
| Shared block hits, top level | 162,355 | 70,723 |
| WAL bytes, top level | 2,198,410 | 2,197,768 |
| Execution time, top level, ms | 502 | 791 |
| Peak RSS, MiB | 1,102 | 1,201 |

The production delivery used 926 statements. Dependency reads took 154 → 148 statements, returned 2,180 → 1,116 rows and recorded 95,204 → 14,027 shared block hits. PostgreSQL had scanned unrelated attempts for each link. Ordered key lookups now read the linked entry and group denials by input set. A revoked receipt still denies the result. The [history regression](../../backend/tests/test_execution_control_growth.py) adds 4,096 unrelated entries.

Reversing the run order reproduced the statement counts and WAV hash. Top-level block hits fell from 151,616 to 71,229 and SQL execution took 903 → 900 ms. Elapsed test time increased in both pairs (12.77 → 19.07 s and 19.68 → 24.14 s). An alternating read-only comparison on the same 61 records and 22 blob keys matched all source bindings and denial flags. Across 40 pairs after warm-up, median lookup time was 5.63 → 5.82 ms for the full closure and 1.48 → 1.43 ms for live facts alone.

The worker uses the locked episode returned with its grant. A new request and its job authorization share one statement. Recognition publishes the manifest and its five byte references together, reuses matching schemas and hands the saved response to processing. The archive still owns recovery after interruption. A metadata-only evaluator write skips privacy propagation only when it has no existing consumers.

The [handoff cases](../../backend/benchmarks/test_episode_handoffs.py) include export and completed resume. Provider calls, searches and audio hashes matched. Completed resume used four statements. The extra cost of each research return remains high.

| Returns | Total SQL before → after | Shared block hits before → after | Execution ms before → after | Object bytes read / published after | Peak RSS after, MiB |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 1,040 → 1,018 | 107,936 → 72,766 | 848 → 1,101 | 2,397,897 / 1,361,576 | 725 |
| 1 | 1,497 → 1,476 | 97,086 → 78,795 | 924 → 1,293 | 2,420,487 / 1,367,205 | 796 |
| 2 | 1,937 → 1,916 | 158,330 → 140,660 | 1,399 → 1,411 | 2,443,198 / 1,372,834 | 929 |
| 4 | 2,810 → 2,788 | 273,318 → 212,615 | 2,292 → 2,184 | 2,488,378 / 1,384,092 | 879 |

Two workers completed separate orders with 15.0 seconds of overlap. Sampling every 100 ms observed up to 10 database sessions including the API, 2 active queries and 0 lock waiters. Machine load varied. Block hits count repeated buffer accesses, not physical disk reads. These runs establish neither a consistent latency gain nor production capacity. Sustained traffic and remote storage remain unmeasured.

## Checkpoint and publication round trips

The [hosted editor order](../../backend/tests/hosted/test_order_lifecycle.py) used Procrastinate, fresh PostgreSQL 17 databases and local files. Both runs produced the same 432,102-byte WAV, served 20 HTTP requests and used the same provider calls. Each ran one research submission and poll, 17 model counts and submissions, one synthesis and one recognition. The store published 22 objects totalling 1,691,963 bytes and read 3,289,148 bytes.

| Measurement | 26195d29 | Batched writes |
| --- | ---: | ---: |
| Application SQL statements | 1,430 | 1,281 |
| Transactions | 426 | 409 |
| PostgreSQL top-level calls | 2,558 | 2,376 |
| Nested calls | 1,995 | 1,997 |
| Shared block hits, top level | 166,125 | 177,431 |
| WAL bytes, top level | 2,176,496 | 2,177,913 |
| Execution time, top level, ms | 667 | 817 |
| Peak RSS, MiB | 1,016 | 910 |

The four worker deliveries used 65, 7, 1,011 and 17 statements respectively. The long production delivery still accounts for 79% of the order. All 93 private checkpoints remain. The writer uses the state already observed by the caller to propose a transition. PostgreSQL returns the locked facts in the append statement. Verification occurs before commit. This removed 93 round trips. Other savings came from publishing input roots with their first resource page, writing episode events with status changes, reading existing semantic results with their sources and checking internal byte batches after staging.

Runtime dependency traversal still returned 408 rows over 96 calls. Dropping reuse of immutable links increased that to 1,420 rows in an alternate run. Keep those links scoped to the operation. Keep the membership gate before traversal so an outsider cannot trigger a dependency walk. The table uses consecutive runs on the same machine. The old test took 16.90 s and the new one took 17.96 s. Checkpoint statements accounted for 145 → 223 ms of server execution and 20,537 → 21,894 shared block hits. The combined statement materializes locked facts and checks admission before the write. It saves a round trip but still performs both operations. Even unchanged runtime inserts varied from 89 to 110 ms. Earlier runs took 769 ms on the baseline and 984 and 1,593 ms on the changed code. Machine load varied and these measurements establish no speedup.

The [handoff cases](../../backend/benchmarks/test_episode_handoffs.py) include assembly, export and completed resume. Provider requests, search counts and audio hashes matched. Each completed resume issued four statements.

| Follow-ups | Total SQL before → after | Export SQL before → after | Object bytes read / published after | Peak RSS after, MiB |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 1,187 → 1,040 | 80 → 80 | 2,397,897 / 1,361,576 | 960 |
| 1 | 1,667 → 1,497 | 93 → 93 | 2,420,487 / 1,367,205 | 1,044 |
| 2 | 2,127 → 1,937 | 104 → 104 | 2,443,198 / 1,372,834 | 912 |
| 4 | 3,037 → 2,810 | 126 → 127 | 2,488,378 / 1,384,092 | 994 |

Two worker processes completed separate workspaces with 24.4 seconds of production overlap. Sampling every 100 ms observed at most 10 sessions including the API, 2 active queries and 0 sessions waiting on locks. This verifies parallel progress only. Large histories, sustained traffic, remote storage latency and production recovery time remain unmeasured.

## Atomic private checkpoints through migration 0066

The [hosted editor order](../../backend/tests/hosted/test_order_lifecycle.py) ran on fresh PostgreSQL 17 databases with Procrastinate and local file storage. Both runs served 20 HTTP requests and delivered the same 432,102-byte WAV. Each submitted and polled research once, counted and submitted 17 model requests and ran synthesis and recognition once.

| Measurement | 05591292 | 0066 |
| --- | ---: | ---: |
| Application SQL statements | 1,462 | 1,430 |
| Transactions | 503 | 426 |
| Object publications | 108 | 22 |
| Object bytes published | 3,393,419 | 1,691,963 |
| Object bytes read | 5,104,785 | 3,289,148 |
| PostgreSQL top-level calls | 2,733 | 2,558 |
| Nested calls | 2,002 | 1,995 |
| WAL bytes from top-level statements | 1,470,946 | 2,198,669 |
| Top-level execution time, ms | 287 | 769 |
| Peak RSS, MiB | 1,151 | 993 |

A checkpoint now commits private provider bytes, the event and the run revision together. Removing object uploads also removes the second authorization pass after upload. The manifest binds prompt and profile references once. The number of input generations fell from 12 to 9. All 93 checkpoints remain, including separate evidence for intent, count and provider response. At this revision each checkpoint still loaded its current state and appended its change in two statements.

The database now holds 70 distinct private bodies totalling 1,701,136 bytes for this order. The object counts exclude database transfers. WAL grew and the client SQL reduction was small. These local runs under varying machine load establish no latency or throughput improvement.

A repeat of 05591292 under the later machine load took 792 ms of top-level SQL time and wrote 1,495,946 WAL bytes. Both baseline runs used 1,462 statements and 503 transactions. Of the final 1,430 statements, 186 loaded and appended checkpoints, 96 loaded runtime dependencies, 52 loaded artifact dependencies and 58 rechecked live facts over previously loaded references. The two-store checkpoint protocol accounted for much of the file traffic and only a small fraction of SQL.

The API can read a certified outcome but cannot write its proof or read raw provider bytes. Missing proof on an existing outcome blocks reads and resume. The explicit audit remains available. A file-backed migration test verified rollback on a missing source and recovery after restoring it. Local MinIO covered cleanup and restore inventory. Migration from a populated S3 bucket was not exercised.

The [handoff benchmark](../../backend/benchmarks/test_episode_handoffs.py) includes assembly, export and completed resume. The comparison uses the previous recorded release cases. Provider calls, search counts and audio hashes matched. Completed resume remained at four statements. Export fetches small provider bodies by page. Ordinary API and catalog reads omit these bytes.

| Follow-ups | SQL before → after | Export SQL before → after | Object bytes read / published after | Peak RSS after, MiB |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 1,218 → 1,187 | 80 → 80 | 2,397,897 / 1,361,576 | 985 |
| 1 | 1,695 → 1,667 | 93 → 93 | 2,420,487 / 1,367,205 | 959 |
| 2 | 2,151 → 2,127 | 104 → 104 | 2,443,198 / 1,372,834 | 1,033 |
| 4 | 3,053 → 3,037 | 126 → 126 | 2,488,378 / 1,384,092 | 995 |

Before removing the legacy recertification path, two worker processes completed separate workspaces with 12.3 seconds of production overlap. Sampling every 100 ms observed at most 10 sessions including the API, 2 active queries and 0 sessions waiting on locks. This verifies parallel progress only. Large histories, sustained traffic, remote storage latency and production recovery time remain unmeasured.

## Reading dependencies and publishing checkpoints

We ran the [hosted editor order](../../backend/tests/hosted/test_order_lifecycle.py) on both revisions in succession with PostgreSQL 17, Procrastinate and file storage. Both orders served 20 HTTP requests and delivered identical 432,102-byte WAV files. They read 5,104,785 bytes and published 3,393,419 bytes each. Provider activity matched across runs, including one research submission and poll, 17 counts, 17 model submissions, one synthesis and one recognition.

| Measurement | `700529f7` | `045112f7` |
| --- | ---: | ---: |
| SQLAlchemy statements | 1,573 | 1,462 |
| Writing stage statements | 851 | 748 |
| Artifact metadata reads | 100 | 64 |
| Standalone checkpoint binding reads | 24 | 0 |
| Attempt and turn descriptor reads | 40 | 28 |
| Standalone role lookups via AccessFacts | 72 | 59 |
| Application transactions | 533 | 503 |
| PostgreSQL top-level calls | 2,910 | 2,739 |
| PostgreSQL nested calls | 2,007 | 2,007 |
| Peak process RSS, MiB | 1,205 | 1,164 |
| Test duration, seconds | 12.75 | 12.47 |

The application saved 111 statements and 30 transactions. Stage and query counts overlap. The stage and lookup breakdown comes from separate instrumented runs before the final deferral of parent-owned binding checks. These took 9.44 and 21.51 seconds. Total statements and transactions matched the final comparison, which disabled stack capture. PostgreSQL top-level execution time was 483 and 492 ms. These samples show fewer round trips. They establish no latency, server CPU or memory improvement.

All 93 journal entries remain. Of these, 51 capture the intent to count, the count receipt with submission intent, and the provider response for 17 calls. They distinguish recoverable work from uncertain dispatch. The writer checks exact source bindings before upload and again at commit. Parent references are resolved before checking external inputs. Large reference sets retain paged checks. Stage configuration and history share one short snapshot. Evaluation and generation share the actor’s membership in this snapshot and check permissions independently. A new dispatch and public reads still require current access.

The [handoff benchmark](../../backend/benchmarks/test_episode_handoffs.py) included assembly, completed resume and export. Every case preserved provider calls, audio hashes and object byte counts. Resume took four statements throughout. The fixtures vary research follow-ups and produce short audio.

| Follow-ups | SQL before → after | Bytes read / published | Peak RSS before → after, MiB |
| ---: | ---: | ---: | ---: |
| 0 | 1,328 → 1,218 | 5,266,993 / 3,037,991 | 1,269 → 1,012 |
| 1 | 1,846 → 1,695 | 5,652,640 / 3,211,085 | 1,067 → 992 |
| 2 | 2,325 → 2,151 | 5,912,816 / 3,299,934 | 1,003 → 1,088 |
| 4 | 3,273 → 3,053 | 6,424,940 / 3,470,942 | 864 → 1,034 |

Two worker processes with one episode slot each consumed orders for different workspaces from one PostgreSQL queue. Both completed research, generation, playback metadata, acceptance and verified download. Production overlapped for 13.8 seconds. Each order made the same provider calls as the single order. The largest worker RSS observed at delivery completion was 966 MiB. Sampling the test database every 100 ms found up to 10 sessions including the API and up to 2 active queries. This small run verifies concurrent progress. It does not measure sustained capacity, contention within one workspace, remote storage or provider quotas.

## Delivery, playback and publication through migration 0065

One [editor order](../../backend/tests/hosted/test_order_lifecycle.py) per version ran against PostgreSQL 17 with the real worker, file storage and simulated providers. The order covered a research poll, production, playback and acceptance.

| Measurement | `6f925d3e` | After 0065 |
| --- | ---: | ---: |
| SQLAlchemy statements | 1,599 | 1,573 |
| Application transactions | 534 | 533 |
| Standalone runtime ID lookups | 43 | 20 |
| PostgreSQL top-level calls | 2,932 | 2,917 |
| Nested calls | 2,002 | 2,012 |
| Peak process RSS, MiB | 1,241 | 1,195 |
| Test duration, seconds | 8.93 | 16.65 |

Both runs served 20 HTTP requests and returned identical 432,102-byte audio. Each read 5,104,785 bytes and published 3,393,419. Both made one simulated research submission and poll, 17 counts, 17 model submissions, one synthesis and one recognition. Combining the publication lock and replay lookup saved round trips. Native queue polls increased from 15 to 23 during the longer run. These samples establish neither a speedup nor a memory improvement.

[Crash recovery](../../backend/tests/hosted/test_procrastinate.py) now retries queued work through Procrastinate. Previously a late acknowledgement raised a missing-job error. With two live workers, both a late finish and a late retry left the replacement attempt running. It completed exactly once in each test. A lost worker after admission still requires explicit recovery. Drain old consumers before rollout.

One additional editor order on each side of the acknowledgement change used 1,573 application statements, 533 transactions and the same HTTP, object and fixture counts as above. The audio SHA-256 matched. PostgreSQL top-level calls were 2,909 and 2,910, nested calls 2,006 and 2,007. Peak RSS was 1,269 and 1,126 MiB. These single runs measure the normal path only.

The [MinIO test](../../backend/tests/hosted/test_waveform_storage.py) observed no audio GET during waveform reads, concurrent opens, withdrawal or object restoration. Missing block hashes now fail before download. The API pool no longer reserves two sessions for checksum builders.

The [index benchmark](../../backend/benchmarks/reusable_source_index.py) included construction and the first search on preloaded synthetic documents, with deterministic inference doubles. Each second pass used a fresh run ID on the same database.

| Documents × 4,000 characters | Cold SQL before → after | Warm SQL before → after | Stored vector bytes on both revisions |
| --- | ---: | ---: | ---: |
| 8 | 38 → 33 | 28 → 23 | 36,960 |
| 32 | 56 → 51 | 28 → 23 | 147,840 |

At 32 documents each cold pass embedded 96 chunks. Neither second pass tokenized or embedded document text. Each pass embedded one query. Peak traced Python allocations for 32 documents were 4.32 → 4.28 MB cold and 3.54 → 3.53 MB warm. The benchmark excludes native model memory, storage fetches, provider traffic and network byte counts.

## Editor order after the writing and storage changes

One [complete order](../../backend/tests/hosted/test_order_lifecycle.py) per
version ran with real PostgreSQL 17, the file adapter and simulated providers.
From login through accepted download, `68bf9ce3` and `3f6328c3` each served
20 HTTP requests and executed four worker commands. Client SQL fell from
1,719 to 1,604 statements and transactions from 541 to 535. The largest
worker command accounted for 105 of the 115 saved statements. First playback
used 13 statements instead of 14 and still used three transactions.

The runs read 5,164,741 and 5,104,785 bytes and each published 3,393,419.
The 432,102-byte downloads matched by SHA-256. Each run made one research
submission and one poll, 17 counts, 17 model submissions, one synthesis
and one recognition call. Peak RSS was 1,052 and 995 MiB. One short episode
cannot establish latency, memory savings or capacity under concurrent load.

The [versioned MinIO tests](../../backend/tests/test_object_cleanup.py)
covered preview, registration in both catalogs, both orders of a publication
race, an uncertain delete and reupload. The PostgreSQL role tests restricted
retirement to the operator. Production retention, backup reconciliation and
scheduler installation remain deployment responsibilities.

## Hosted execution after migration 0058

Owners and editors can start work. [Membership changes](../../backend/tests/hosted/test_worker_grants.py)
invalidate queued consent. The worker checks the current grant and delivery as
it records each physical submission with the native intent. The installation
stop switch and provider ceilings still apply. A replay or an uncertain response
cannot authorize a second submission. A [repair retry](../../backend/tests/hosted/test_repair_recovery.py)
requires a known refusal and fresh consent. [Upgrade tests](../../backend/tests/hosted/test_generation_migration.py)
cover old dispatch identities and the separation of archived account data.

### First playback and retries

The [editor order](../../backend/tests/hosted/test_order_lifecycle.py)
covers two logins, a membership grant, show creation, duplicate submission,
research submission and one terminal GET, a worker handoff, synthesis,
recognition, first playback, approval, replay, rejection of a stale revision
and full delivery to the owner. The earlier run included the required
credit, quote and spend grant. Both used the file adapter, PostgreSQL 17
and short fixture audio. Three runs per version gave identical counts.

| Complete operation | `8a2a3387` | `b8853e67` |
| --- | ---: | ---: |
| HTTP requests | 21 | 20 |
| Client SQL statements | 1,832 | 1,717 |
| Transactions | 569 | 557 |
| Bytes read through storage | 5,596,843 | 5,164,741 |
| Bytes published | 3,393,419 | 3,393,419 |
| First media request, SQL / transactions | 24 / 7 | 13 / 3 |
| First media request, master bytes read | 432,102 | 0 |
| Peak process RSS range, MiB | 996–1,412 | 1,015–1,444 |

Both versions produced the same master with 17 counts, 17 model submissions,
one synthesis and one recognition. No provider call ran during acceptance
or replay. The count includes manual claims and a test clock adjustment.
It excludes background scheduling and real network latency. The earlier
four-handoff order below is a separate workload. Memory varied across
runs, particularly during ONNX initialization. The 19 storage integration
and related checks used a disposable local MinIO server. All eight legacy
journal recovery cases passed after migrating copies of both fixture databases.

### Worker ownership after migration 0062

Procrastinate owns the project mutex, worker heartbeat, retry delay and
delivery ID. Podgen checks the initiating grant and records the outcome.
[Crash tests](../../backend/tests/hosted/test_procrastinate.py) run two
recovery transactions against one stalled worker. Only a queued request
can restart. A lost worker cannot publish a result or a provider intent.

Three fresh processes per version ran the [editor order](../../backend/tests/hosted/test_order_lifecycle.py)
against PostgreSQL 17 with fixture providers. Medians include worker startup,
a delayed poll, production handoff, playback and acceptance.

| Measure | Before (`ba14253c`) | Native ownership |
| --- | ---: | ---: |
| Test duration, seconds | 8.16 | 8.88 |
| PostgreSQL top-level calls | 2,984 | 2,932 |
| Nested calls | 2,003 | 2,002 |
| SQLAlchemy statements | 1,599 | 1,599 |
| Peak process RSS, MiB | 1,169 | 1,125 |

All six orders returned identical 432,102-byte audio. Each read 5,104,785
bytes, published 3,393,419 bytes and issued 20 HTTP requests. Provider
fixtures recorded one research submission and one poll, 17 counts,
17 model submissions, one synthesis and one recognition. One new run
reached 3,108 top-level calls, including 178 extra document normalization
calls. The cause of this variation remains unknown. The timing and memory
samples do not establish production throughput or memory savings.

A separate 43-second hold in the episode slot with all three consumers
enabled used three PostgreSQL sessions per worker. Top-level calls went
from 242 to 127, including transaction control. Fetches increased from
64 to 86. The stock connector polls every second, so a handoff can wait
one polling interval. Autocommit removes transaction round trips around
single queue functions. Enqueueing and provider intents still commit
atomically with application state. Both versions finished the held command.

### Delivery after migration 0059

Use Procrastinate 3.12.0 on the existing PostgreSQL server. The original
A1, B1, A2 test assumed a round-robin policy. Equal-priority eligible jobs
now use FIFO, giving A1, A2, B1 with one consumer. A large backlog in A may
delay B. [Delivery checks](../../backend/tests/hosted/test_procrastinate.py)
cover rollback, cancellation, restricted roles, concurrent recovery,
worker loss before and after execution starts, and project exclusion.

The [editor order](../../backend/tests/hosted/test_order_lifecycle.py)
now uses live consumers through submission, a delayed poll, handoff and
acceptance. The previous deployment (`44bb870c`) ran the same test with
the same 150 ms fixture delay. Three fresh processes ran each version.
A shared transport lock initially delayed the handoff until the next poll,
raising median test time to 11.91 s. In 0059 separate route mutexes let consumers
act on the original notification. The database still prevents concurrent
execution of two commands for one project.

| Median across three orders | Previous worker | Procrastinate |
| --- | ---: | ---: |
| Test duration, seconds | 7.70 | 7.74 |
| SQLAlchemy statements | 1,732 | 1,688 |
| PostgreSQL top-level calls, including transport | 3,075 | 3,086 |
| Nested server calls | 1,920 | 2,002 |
| Peak process RSS, MiB | 1,142 | 1,109 |

All six masters matched, as did the provider calls and 3,393,419 published
bytes. The repository read 5,164,741 / 5,104,785 bytes in the first pair.
Procrastinate takes over scheduling at a small additional SQL cost. The first
Procrastinate worker increased the connection ceiling from 15 to 22.
The timing ranges overlap. This short fixture cannot establish a throughput
or memory improvement under sustained load.

The [contention test](../../backend/tests/hosted/test_worker_contention.py)
holds a production slot and finishes another project's acceptance. A completed
poll hands the original command back to a production slot. Publication still
requires the current delivery. The new and repaired masters include 256 RMS
bins. Opening an older unindexed master with an empty cache can still require
one complete authorized read.

### Worker connections

Three fresh processes per version ran the same [hosted order](../../backend/tests/hosted/test_order_lifecycle.py)
on PostgreSQL 17. The worker used its own service pool with all three lanes
enabled. A separate observer sampled worker sessions in `pg_stat_activity`
with a 5 ms sampling delay, excluding the API, observer and test harness. Idle measurements
used a fresh worker without queued jobs. An active pool can retain a second
application connection after the order ends.

| Median | First Procrastinate worker (`4f808ba9`) | Shared sessions (`42eaacf4`) |
| --- | ---: | ---: |
| Configured ceiling | 22 | 10 |
| Idle sessions | 8 | 3 |
| Peak sessions during the order | 11 | 4 |
| Order duration, seconds | 8.40 | 8.14 |
| SQLAlchemy statements | 1,722 | 1,719 |
| PostgreSQL top-level calls | 3,161 | 3,149 |
| Nested calls | 2,011 | 2,011 |
| Bytes read | 5,164,741 | 5,164,741 |
| Peak test process RSS, MiB | 1,069 | 1,047 |

The first shared-session run logged 3,503 server calls. The extra 354
calls came from a document normalization query. Application statement
counts were identical across all three runs. The origin of those extra
calls was not established.

In the shared-session build, one connection handled short Procrastinate queries. A second handled
notifications and advertised availability. Application locks share a
session within one execution. The [pool test](../../backend/tests/hosted/test_worker_pool.py)
overlaps one or two episodes, three downloads per episode, a preview,
acceptance, maintenance and a health probe. The [reconnect test](../../backend/tests/hosted/test_worker_queue.py)
terminates the availability session and verifies recovery.

All six orders returned the same 432,102-byte master, published 3,393,419
bytes and made 20 HTTP requests. Fixture providers recorded one research
submission and one poll, 17 counts, 17 model submissions, one synthesis
and one recognition each. The sample measures connection demand for one
order. It cannot establish fleet throughput, production latency or memory
improvements. A slow transport statement can delay all lanes until its
timeout. The original build polled after a missed notification.

## Cost of one hosted order

The following measurements through the recovery drill describe earlier
revisions. Quotes, credits, settlement and separate spending grants were
removed in 0058. Historical totals include work that no longer runs.

At `090cf797` the earlier queue comparison already showed 64 statements for a
single pending poll. Testing only its growth missed the absolute cost. The
retained episode starts after initial research. Neither result qualifies the
uninterrupted hosted path on its own.

The full comparison starts with browser login and includes one preview, a
60-minute request with short fixture audio, an identical retry, two unchanged
polls, four additional research jobs, review, acceptance and delivery. Each
worker row starts before claim and ends after release or settlement. The
fixture advances the queue clock between claims. The file adapter releases
authorization snapshots as remote storage would. This exercises the real
HTTP application and SQL, without measuring provider or S3 latency.

| Action | Client statements | Transactions |
| --- | ---: | ---: |
| Login including session | 19 | 4 |
| Workspace session | 2 | 1 |
| Preview worker, four generations and one synthesis | 378 | 119 |
| Quote / start / replay | 23 / 33 / 10 | 6 / 7 / 4 |
| Claim through research submission and release | 93 | 26 |
| Unchanged GET and release, each | 65 | 17 |
| Initial completion through first follow-up | 610 | 172 |
| Following three handoffs | 757 / 776 / 776 | 199 / 200 / 200 |
| Last answer through writing, speech and settlement | 2,227 | 603 |
| Episode detail / library / history | 2 / 2 / 2 | 1 / 1 / 1 |
| Acceptance request / worker | 8 / 26 | 2 / 8 |
| Waveform / first range / script download | 31 / 19 / 10 | 7 / 3 / 4 |

The entire fixture used 6,071 statements, including the four for the operator
credit and seven inside the synthetic recognizer. Local file snapshots kept open
over object reads gave 62 statements and 16 transactions for the same unchanged
poll. The comparison tracks the actual operations, including repeated charges,
authorization and server work. The polling interval stays at 15 seconds.
Use the [operation boundaries](../../docs/podcast-production/full-operation-persistence.md)
to assess what work belongs on each path.

## Account and library

The [browser tests](../../backend/tests/hosted/test_browser.py) use the
authorization code exchange, signed test tokens, cookies and browser headers.
Concurrent first logins share one private workspace. Account suspension ends
sessions. Removing and restoring a membership never revives old job consent.
The API, worker, operator and optional voice publisher have separate
[database roles](../../backend/tests/hosted/test_service_roles.py).

A restricted PostgreSQL test reproduced two failures hidden by owner connections.
The first authorized read after a dependency change could fail to rebuild the
derived requirements. A script committed just before a worker interruption
could fail to acquire its validation record. The API can now rebuild both.
It cannot change the input manifests, append replies or undo withdrawals.
The offline publisher can prepare, release and withdraw a sample without
customer sessions, credit or job control.

With authenticated workspace resolution, GET session, shows, episode list,
detail and history each used two statements in one transaction. Funding used
three. Ordinary reads never submit research or run production. The offline
schema matched the mounted API on 37 paths and 42 operations.
The [TypeScript export](../../docs/podcast-production/hosted-api.md) compiled
with strict checking, exact optional properties and checked indexed access.
The client fixture covered session selection, the documented episode request,
quote headers, confirmation, pause, repair, preview and both download formats.
Omitting a revision, injecting a supplier price in a literal or leaving out
the start quote header failed the expected type checks. Server checks still
apply independently of client types.

## Queue and recovery

A local research job submitted once, yielded its slot, polled once and yielded
again. Adding 5,000 terminal commands left admission, first claim through yield,
second claim through yield and pause at 9, 93, 64 and 7 SQL statements. This
trial predates the bounded lock waits. With both lanes idle the old process
ran ten pooled statements in 2.25 seconds. The replacement ran zero between
scheduled checks and kept one dedicated LISTEN connection.

A locked project previously stalled other workspaces and expired an unrelated
preview. A writer could also publish after losing the lease during a lock wait.
[Contention checks](../../backend/tests/hosted/test_worker_contention.py)
cover these cases. With bounded waits, a complete two-lane scheduler cycle
went from 30 to 34 statements in 13 transactions. Four local settings bound
the two claims, renewal and the wakeup scan. Across 15 interleaved pairs,
median cycle time changed from 4.93 to 5.59 ms without history and from
4.64 to 5.02 ms with 4,096 finished jobs per lane.

One remaining stall was outside the scheduler. A row lock on the first
workspace's balance during settlement prevented the second preview from
starting for the entire five-second observation. With service connection
limits, the second preview completed while the first balance remained locked.
The expired first claim was recovered without another dispatch. A separate
worker test stops automatic polls when a successful HTTP status carries
an unusable research reply. Explicit resume issues a GET on the original
job. The three requests were one submission and two status reads.

The old eight-connection pool timed out on overlapping downloads in both
controls with three concurrent episodes. Slot-based limits let all three
finish. One episode used up to 6 connections. Three used 18 of 26 plus the
separate listener and reached 2.35 GiB process RSS. This higher concurrency
is outside the initial deployment recommendation.

After a forced process exit with research pending, playback returned 206.
Repeating the accepted request returned 202. New paid work returned 503.
A replacement consumer recovered the order, issued the same 37 physical
submissions as the control and captured 120 test credits once. A missing
supplier price kept an independent liability. The installation pause blocked
new quotes while preserving settlement. Expired sessions remained unusable
after reinstatement.

A historical repair measurement covered five proposals on the same master.
Batching reduced preparation from 910 to 164 statements and from five master
reads to one. The selected frame ranges matched.

## Private playback and hour-long audio

For disjoint ranges in one authenticated 256 KiB block, the original hosted
path issued a GET for each part. The current implementation issues one,
verifies each block and rechecks access before delivering each part. Different
blocks may require additional GETs. The last change (`8f2516ef`) combined
binding and runtime checks. Medians below are from 15 interleaved pairs per
layout on the same PostgreSQL database and local MinIO bucket.

| Hosted request | Initial SQL | Before last change / after | Transactions | Median ms before / after |
| --- | ---: | ---: | ---: | ---: |
| 128-byte seek | 29 | 22 / 20 | 3 | 40.68 / 39.44 |
| Three parts | 47 | 32 / 28 | 5 | 65.07 / 62.67 |
| Sixteen parts | 164 | 97 / 80 | 18 | 185.77 / 188.16 |

A broader join of all artifact and runtime metadata reduced statement counts
but increased the 16-part latency in two paired trials. It was discarded.

Hour-scale measurements used a deterministic mono signal and real FFmpeg.
The script, provider and database fixtures were separate from the full-size
signal-processing run. These checks cover capacity and byte identity. They cannot evaluate voice quality.

- **Assembly and recognition preparation.** For 360 s of 24 kHz input,
  streaming lowered peak process RSS from 440 to 176 MiB. For 180 s at
  48 kHz it fell from 325 to 209 MiB. The WAV, FLAC, frame map and proofs
  matched. For 120 consecutive 30 s segments at 24 kHz, assembly took
  176.57 s and FLAC preparation 6.41 s. The 48 kHz, 24-bit master was
  518,400,102 bytes. Peak process RSS was 861 MiB. The largest sampled
  temporary footprint was 1,209,600,204 bytes.
- **Repair.** On a 150 s recording, a contextual retake kept the same WAV,
  PCM, proof and timeline while reducing median process RSS from 294 to
  158 MB. Wall time was 3.55 / 3.60 s. On the hour master a single middle
  replacement took 67.97 s with 1,119 MB peak RSS. Ten logical local reads
  transferred 1,555,616,297 bytes including three parent checks. Seventeen
  writes staged 524,282,299 bytes. The test used the file store, an in-memory
  journal and one simulated synthesis and recognition response each.
- **Delivery.** A simplified journal bound the full hour master to authenticated
  requests against PostgreSQL and private S3. One complete stream fell from
  385 to 260 statements in 126 transactions. Four concurrent streams fell
  from 1,540 to 1,040 in 504 transactions. All 2,073,600,408 bytes verified.
  Local elapsed time was 7.81 / 7.72 s. Peak process RSS rose from 331 to
  359 MiB. Revoking access after 4 MiB blocked the next block. A cold waveform
  needed one GET and 22 statements. The saved waveform used one HEAD,
  no audio bytes and 14 statements.

## Mixed workload

The API and worker ran as separate processes with separate database identities
and storage clients. Two 60-minute orders with four follow-ups each and four
previews ran while clients browsed, polled and sought through existing media.
The transports returned short recordings (144,000 frames at 48 kHz, three seconds).
For this test the poll interval was 0.5 s and lease 15 s. Production defaults
are 15 and 120 s. The test exercised scheduling, actual indexing and delivery
without modelling external latency or the cost of generating a full hour.

| Endpoint | Requests | p50 ms | p95 ms | p99 ms |
| --- | ---: | ---: | ---: | ---: |
| Episodes | 113 | 4.76 | 14.85 | 23.08 |
| Workspace session | 58 | 3.72 | 11.90 | 13.02 |
| Accepted episode | 113 | 3.93 | 14.92 | 26.02 |
| Audio range | 102 | 33.17 | 50.80 | 59.48 |
| Active progress | 113 | 3.00 | 5.33 | 7.72 |
| Preview status | 52 | 2.69 | 5.00 | 10.76 |

The run finished both orders through acceptance and all four previews in
30.84 s with no errors or remaining credit holds. The four background clients
received 284 HTTP 200 and 102 HTTP 206 responses. The other rows above measure
the order monitors. Median delay from eligibility to claim was 0.62 s for 12
command claims and 2.22 s for four previews. The corresponding p95 values of
8.08 s and 5.88 s are sample maxima. Three preceding runs finished in
32.12–32.90 s without errors.

| Process | Application SQL | Peak pooled / limit | CPU seconds | Sampled RSS MiB | Visible temporary bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| API | 3,422 | 2 / 14 | 2.64 | 163 | 0 |
| Worker | 17,541 | 6 / 12 | 12.85 | 1,051 | 591,322 |

The API read 28,219,366 bytes in 107 GETs. The worker read 14,172,228 bytes
in 450 GETs and uploaded 2,683,051 bytes in 194 PUTs. The visible-file sample
excludes anonymous files and may miss short-lived codec buffers. Container
limits are headroom choices. A combined hour-long run with both lanes at those
limits and production networking remains unmeasured.

With 12 partial POSTs pending, the next request returned 503 and a five-second
retry interval. Disconnects restored all slots. In a burst from one address
40 requests succeeded and 50 returned 429. A different peer still received
200. Health and metrics were available only on the private listener.

### Full-hour delivery

At `0deb4a09`, one new 60-minute order ran through the hosted API and a
separate worker with the default 15 s poll and 120 s lease, four follow-ups,
six previews and four background clients. The harness used real PostgreSQL,
versioned MinIO, the native search index, FFmpeg and the HTTP player. It
supplied synthetic words, tone recordings and timestamped recognition.
This checks delivery, storage and isolation. Speech quality, provider latency
and deployment hardware need separate tests.

Two failures appeared only after increasing the workload.

- The 6,000-character setting produced parts that exceeded the selected
  adapter's 2,000-character maximum. A deterministic differential check
  compiled 9,380 requests from 120 Unicode scripts across five adapters.
  All 504 previously accepted layouts kept their boundaries and all 96
  rejected layouts became deliverable. The [native tests](../../backend/tests/test_speech_partition.py)
  check offsets, UTF-16 sizes, row limits and inserted separators.
- The signed S3 multipart upload of a saved recognition request was treated
  as a form submission. MinIO accepted 924 bytes with either content type.
  At 16,778,048 bytes only the opaque binary upload succeeded. It round-tripped
  with the original digest. The recognizer still receives the serialized
  form and its exact boundary. The hour run archived a 181,153,633-byte body.

The final script contained 50,358 spoken characters across 33 deliveries
and 8,376 recognized words. The 3,600 s WAV was accepted and downloaded
in full. Its 518,400,102 bytes matched the accepted digest. The download
took 2.86 s. The entire exercise took 372.96 s with zero HTTP errors, pool
timeouts or remaining customer holds.

| Endpoint | Requests | p50 ms | p95 ms | p99 ms |
| --- | ---: | ---: | ---: | ---: |
| Episodes | 1,413 | 4.21 | 12.52 | 28.09 |
| Workspace session | 727 | 3.36 | 10.32 | 13.84 |
| Accepted episode | 1,413 | 4.24 | 12.47 | 29.25 |
| Audio range | 1,245 | 38.74 | 63.36 | 94.77 |
| Active progress | 887 | 3.73 | 11.25 | 23.93 |
| Preview status | 63 | 3.76 | 8.36 | 12.40 |

| Process | Client SQL | Peak pooled / limit | CPU seconds | Sampled RSS MiB | Visible temporary bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| API | 35,161 | 3 / 14 | 33.36 | 241 | 0 |
| Worker | 24,492 | 6 / 12 | 32.45 | 997 | 1,209,600,204 |

The first four rows of the latency table cover the background clients.
The last two cover order monitors. Six command claims had 0.01 s median
delay from eligibility and 0.02 s maximum. The corresponding values for
previews were 1.36 and 5.66 s. Resource samples exclude child processes and
anonymous scratch files. CPU seconds exclude the FFmpeg processes.

The API received 1,365,174,450 bytes in 1,254 object reads. The worker
received 1,049,306,111 bytes in 152 reads and uploaded 1,302,498,700 bytes
in 782 single writes and 74 parts across four multipart objects.
The order's command executions accounted for 18,098 of the worker's SQL
statements in 3,693 transactions. Each of the 63 complete intervals between
successive narrator turns cost 98 statements in 20 transactions. The interval
after the final turn includes editorial checks. Rendering, verification and
publication after choosing the speech fragments used 5,177 statements.
The remaining worker traffic includes scheduling, previews and settlement.

### Repeat after the speech changes

At `17560fa5`, the same workload delivered an identical 518,400,102-byte
master. All six previews completed. The four background clients received
3,545 full responses and 1,239 partial responses. No requests failed, no
connection timed out and no credits remained held. The exercise took
371.60 s, including 2.89 s for the final download.

| Endpoint | Requests | p50 ms | p95 ms | p99 ms |
| --- | ---: | ---: | ---: | ---: |
| Episodes | 1,411 | 4.19 | 11.55 | 19.68 |
| Workspace session | 724 | 3.34 | 10.23 | 19.76 |
| Accepted episode | 1,410 | 4.22 | 11.78 | 21.30 |
| Audio range | 1,239 | 39.15 | 58.54 | 82.64 |
| Active progress | 883 | 3.75 | 10.41 | 15.46 |
| Preview status | 64 | 3.94 | 11.33 | 17.03 |

Command execution fell to 16,694 statements and 3,430 transactions.
All 1,404 saved statements came from rendering and publication, down to
3,773. Worker reads stayed at 1,049,306,111 bytes. Uploads totaled
1,302,498,676 bytes. The API read 1,363,601,586 bytes in 1,248 GETs.

| Process | Application SQL | Peak pooled / limit | CPU seconds | Sampled RSS MiB | Visible temporary bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| API | 35,044 | 3 / 14 | 32.76 | 235 | 0 |
| Worker | 22,971 | 5 / 12 | 31.00 | 926 | 1,209,600,204 |

Median and maximum claim delays were 0.01 / 0.02 s for commands and
1.43 / 5.78 s for previews. Keep one slot per lane for the pilot. Recheck
provider latency, storage traffic and process limits on the target hosts.

## Recovery drill

A database restore into an isolated installation invalidated six sessions.
A missing object blocked verification. Restoring the required bucket version
allowed all 573 objects (140 registered blobs and 433 execution objects,
13,007,734 bytes) to verify. An old session returned 401 and another workspace
received 404. Fresh login restored authorized access. Both the candidate and
the earlier compatible reader (`9576c67f`) returned the same script, audio
digest and credit balance. The 175 dispatches were unchanged. This verified
a read rollback with spending closed. No older worker consumed new jobs.

A second restored database exercised the packaged `isolate-restore` command
with the operator role. It disabled spending and invalidated six sessions and
one pending login atomically. Row digests across 16 other tables matched,
including 14 episodes, 75 credit entries, 36 purchases and 551 dispatches.
The wrong database name and a stale revision both failed. A forced failure
of the final audit insert rolled back both deletions and the spending change.

### Release image and login

The arm64 image built from `17560fa5` ran as UID 10001 with a read-only
root filesystem. All 1,007 source, migration and configuration file digests
matched the checkout. The worker opened both search models read-only. Both
services passed readiness. The packaged OpenAPI document matched the offline
export. The same image migrated a new PostgreSQL 16 database and upgraded a
restored `0053` database to `0054_repair_batches`. The restore used a portable
logical dump of the PostgreSQL 17 fixture.

The operator paused spending and the worker verified all 1,349 objects
(23,739,914 bytes) in the restored installation. Three legacy recognition
forms produced MIME header warnings. Their stored media type lacked a
boundary. Length and digest verification passed. The
[new archive format](../../backend/src/podgen/runtime/recording/fidelity/prepare.py)
stores those bytes as binary. Existing references were left intact.

With both services running, the authorized script and acceptance downloads
returned 200, a stale revision returned 409 and a different workspace
received 404. The full audio digest and a range within it matched. The
dispatch count stayed at 551. The six restored sessions here were artificial
credentials retained for an isolated upgrade test. In a recovery, run
[`isolate-restore`](../../docs/podcast-production/hosted-deployment.md#restore-and-rollback)
before giving users access.

The fresh database also served a separate login rehearsal. A local HTTPS
proxy and a signed [test issuer](../../backend/tests/hosted/oidc_support.py)
ran over sockets with a temporary trust root. Closed registration rejected
an unapproved subject. Two approved accounts got two private workspaces.
One created a show and draft and shared it with a viewer. A bad CSRF token
failed. Membership withdrawal immediately hid the draft. Login after logout
reused the account, workspace and draft. Logout left zero active sessions.
The API logged no request data, including during denied requests. This
exercise used an HTTP client following redirects and made no paid submissions.

In a separate browser test, two tabs shared the workspace. The browser
followed a cross-site redirect through a signed test issuer. A wrong CSRF
token returned 403. A saved draft appeared in both tabs. After logout in one
tab, the next session read in the other returned 401. Signing in again
restored one show and one draft. No provider dispatch was recorded.
The test used a temporary client on loopback and a proxy that translated
test origins and passed cookies unchanged. Test the finished frontend,
public HTTPS proxy and selected identity provider together before launch.
