# Research polling and source reads on one complete episode

The retained episode “Как расшифровали египетские иероглифы” used 21,744 client SQL statements after the change, down from 22,827 (4.7%). PostgreSQL, retrieval, file storage, audio assembly and export ran locally. Remote calls replayed the original responses. Both runs used the same historical source snapshot and warmed document projections because the current model instructions differ from the recording.

| Stage | Before | After | Work visible in the episode |
| --- | ---: | ---: | --- |
| Research | 2,662 | 1,948 | One job submission and 27 status polls. The coordinator used to open the commission and approval before the research runner opened them again. |
| Materials | 5,538 | 5,174 | The report cited 54 distinct URLs. The episode admitted 51 available, one partial and two unavailable sources. |
| Writing and review | 12,129 | 12,129 | 84 model turns and 84 exact input counts, including 23 planning turns, 24 plan review turns and 21 turns in the first fact review. Two rounds of script revisions. |
| Audio | 470 | 470 | Two speech responses and assembly of the master. |
| Export | 1,895 | 1,890 | Emits the research and writing archives alongside the script and audio. Export is a separate call after assembly in this measurement. |
| Preparation, setup and completed resume | 133 | 133 | Resuming the completed episode issued five SQL statements and zero provider calls. |

The count includes statements that write checkpoints, acquire locks or establish a read snapshot. In writing, the baseline recorded 1,089 statements setting transaction isolation. An auxiliary cold outcome read of 16 statements per version is excluded.

## What repeated

* At each research dispatch the run lock now covers the decision to reuse or create the approval. The request and approval are opened together. Pending responses also avoid a second result lookup inside the same status calculation. Previously the coordinator’s two lookups alone generated 388 SQL statements across the episode. Existing approvals keep their original terms. A missing acknowledgement still cannot trigger a second submission.
* On admission the source revision, chosen representation and text share one bounded read per source. Reading local text can reuse the dependencies already verified to open the representation. Remote storage releases the snapshot before I/O and rechecks the binding after it returns. For the full 54-source list this step used 842 → 478 statements. On the same restored database and files, eight alternating before/after pairs returned equal source records, documents and bindings. Median time was 562 → 367 ms.
* There is also repetition in the editorial work itself. The archived tools recorded 72 calls with 59 distinct name-and-argument combinations. The planner and plan reviewer each opened the same nine report passages. The fact reviewer opened three of them again. The archived passage texts match. The remaining duplicate was a second listing of sources. These actions belong to separate model turns. Their count alone does not establish how many SQL statements are avoidable.
* The historical writer also made 429 single-record metadata queries on one stack while collecting selections for the accepted plan. Current source uses paged event projections for this operation. Assigning those historical queries to the current release would require a current run of comparable size.

## Whole-operation checks

| Operation | Client SQL | Measured phase wall time, s | Peak process RSS, MiB | Streamed object bytes |
| --- | --- | --- | --- | --- |
| Current release, one document | 6,309 → 6,258 | 7.10 → 9.36 | 1,006 → 1,147 | 5,925,024 → 5,924,156 |
| Current release, 32 documents | 10,677 → 10,409 | 12.30 → 16.28 | 1,483 → 1,185 | 6,341,745 → 6,340,877 |
| Historical episode | 22,827 → 21,744 | 276.41 → 301.24 | 1,131 → 1,078 | 715,198,973 → 715,196,108 |

Each full timing is one observation per version with tracing. The historical writing phase took 194.89 → 216.32 s with identical SQL volume. Total top-level PostgreSQL execution was 4.12 → 4.72 s. The pairs establish lower query volume. They do not establish an end-to-end speedup. Remote storage latency and production traffic were not measured.

Both current fixtures preserved the normalized model requests, master audio and provider counts (15 generations, 15 counts, one research response, one speech response and one fetch per document). The historical native request checks passed, and the before/after final text and WAV were byte-identical. One fewer object read per episode accounts for the lower byte totals. Published bytes matched at 2,967,700, 3,119,969 and 414,302,686 respectively. Object counters exclude reads from the local Unicode projection cache.

The isolated current snapshot without evaluation reports passed 109 of 110 selected tests, plus both full operation probes. The selected tests cover concurrent submissions, recovery, legacy adoption, unchanged approvals and withdrawal during a remote source read. The single failure also reproduced on the unmodified baseline. The turn-selection test listens for three queries matching an old SQL string and observes zero. Full suite and paid generation were not run.

Raw profiles, request comparisons, exports and timings are in `tmp/episode-access-rebuild/`. The pairs are `native-batch` / `native-poll-source` and `release-{episode,32}` / `poll-source-{episode,32}`. The alternating source-only timings are in `poll-source-paired.json`.
