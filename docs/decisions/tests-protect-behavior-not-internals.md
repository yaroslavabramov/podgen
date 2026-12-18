# Tests protect product behavior, not internals

Status: accepted, 2026-12-18

Context. About half of the suite pinned historical request bytes, counted SQL
statements, or exercised authorization caches and lab tooling. Simplifying code
broke those tests while the product behaved the same.

Decision. Keep tests for end-to-end episodes through the API and worker, money
(no repeated paid call, uncertain outcomes, dollar limit, stop switch), access
and workspace isolation, SSRF protection, source extraction and search, the
model-facing requests of `production/1`, audio, and pure functions with real
logic. Do not assert SQL counts, cache hits or historical bytes.

Consequences. If a test fails after a simplification that keeps behavior, change
the test, not the code. Measure performance in `evals/reports/` instead.
