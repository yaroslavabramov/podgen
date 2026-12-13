# HTTP transfers on two previously failed sources

The December 13 exploration run used a 45-second profile, a 50 MiB limit and PDF text-layer extraction. The original govinfo.gov request and browser fallback both timed out. A separate direct request with the old client confirmed that headers arrived at 1.16 s and the HTTP body was interrupted at 45.01 s. The lo2.org request exceeded the declared size limit, then the browser timed out. The old archive has no per-attempt partial byte counts, SQL or peak memory measurements for these two documents.

## Live checks

Each check used a fresh PostgreSQL 17 test project, the real HTTP transport and filesystem object store. Timing starts before acquisition and ends after publication. The source URLs came from the [exploration run](2026-12-13-explore/README.md). No research or generation provider was called.

| Source | Time | HTTP calls | Body bytes consumed | SQL | Object bytes written / read |
| --- | ---: | ---: | ---: | ---: | ---: |
| [lo2.org](https://lo2.org/pdf/pubs/bwill/ethics_of_obscenity.pdf) | 0.84 s | 1 | 0 | 27 | 0 / 0 |
| [govinfo.gov](https://www.govinfo.gov/content/pkg/GPO-CDOC-106sdoc3/pdf/GPO-CDOC-106sdoc3-3-3.pdf) | 67.41 s | 1 | 20,111,179 | 62 | 20,493,154 / 20,493,154 |

The first response advertised 101,591,407 bytes. The loader rejected it before consuming the body. The second document was saved and its text extracted. Replaying the two completed operations used 6 and 13 SQL statements respectively and no additional HTTP or object I/O. Peak process RSS including the test harness was 169,345,024 bytes. These are individual observations on live hosts. They do not estimate end-to-end research speed.

## Recovery

A second live run injected a connection reset after 1,059,117 bytes. Govinfo returned HTTP 206 for the remaining 19,052,062 bytes. The published original had the same SHA-256 as the uninterrupted download (`6905409fd6314be971d7c347c3605ba8fdccd803a024bb6aefea46913df88ce5`). The operation took 66.98 s and two requests with the same total body bytes, SQL count and object I/O. Process peak RSS was 164,085,760 bytes. Replaying it made no network requests. This checks one in-process continuation. Process loss discards uncommitted partial bytes.

Local measurements and scripts are under `tmp/read-batch/`. The [offline regression suite](../../backend/tests/test_source_transfer.py) covers idle and hard limits, aborted connections, changed validators, unsupported ranges, dispatch cancellation, terminal replay and historical request handling.
