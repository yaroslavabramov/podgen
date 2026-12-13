# Supplemental source reads · 13 December 2026

A local line research run took 9.230 s on `5825ea62` and 3.754 s with `line-research/3` (2.46×). This measures one scripted run per version. It cannot predict live website latency.

| Complete line | Before | After |
| --- | ---: | ---: |
| SQL statements | 3,930 | 3,111 |
| HTTP fetches (simulated) | 24 | 24 |
| Response bytes | 727,742 | 727,742 |
| Object bytes read | 2,912,887 | 2,912,887 |
| Object bytes published | 1,455,541 | 1,455,541 |
| Process peak RSS, bytes | 141,803,520 | 126,418,944 |

The benchmark runs `advance` with PostgreSQL 17, a fresh filesystem store, real extraction, publication, admission and tool journaling. Five scripted model replies request three groups of eight new URLs and a repeat of the first group, then finish with no findings. Each simulated HTTP call waits 250 ms and returns its URL followed by 20 copies of the plain-text ARTICLE fixture. No provider, live DNS, browser fallback, PDF, vector indexing or remote storage was exercised. Bytes count store operations including verification, excluding filesystem metadata. Peak RSS includes the test harness.

Separate reader measurements for groups starting with 0, 8 and 16 prior admissions went from 1,198 / 1,216 / 1,216 SQL statements to 985 / 991 / 991. Rereading the first eight after 24 admissions went from 184 to 28 statements with no fetches. Admission history is still read in batches of 64 once per group. Network operations run up to three at a time. Browser and extraction still share a single local slot.

The [regression tests](../../backend/tests/test_line_document_batch.py) exercise out-of-order completion, concurrent ownership, duplicate windows, partial publication, redirect aliases, recovery after an interrupted download and serial replay of older versions. Local benchmark scripts and outputs are in `tmp/read-batch/`.
