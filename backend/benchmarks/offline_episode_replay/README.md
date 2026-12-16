# Complete offline episode replay

Run sequentially against a pre-episode PostgreSQL dump. The runner creates an
isolated database/object directory, migrates it using `--code-root`, and invokes
the ordinary episode product. It does not connect to the live database.
The disposable cluster runs ANALYZE and CHECKPOINT before measurement, with
autovacuum off and a 30-minute checkpoint interval. Keep other SQL clients off
the replay database until the worker exits. These settings isolate benchmark
noise and apply exclusively to the disposable cluster.

Inputs are private retained artifacts, not checked into Git:

- `--state`: actor/project identities and the source object-store directory.
- `--dump`: database snapshot before the episode or after admission, before the first
  writing turn. Use the latter to test resumability if provider or compiler defaults
  have changed since the recording. Report which steps predate the snapshot.
- `--export`: the complete original production export, including native requests,
  responses, count receipts, research exchanges and final audio.
- `--fixtures`: `fetch-fixtures.json`, `audio-fixtures.json` and their `body_file`
  payloads. Fetch entries contain requested/resolved URL metadata, role, full
  extraction result and retained HTTP body. Audio entries bind the exact synthesis
  request to its complete HTTP receipt/body.
- `--code-root`: checkout being measured; baseline and candidate use the same inputs.
- `--out`: a new directory. `--pg-bin`: PostgreSQL 17 binaries with pgvector and
  pg_stat_statements installed.

To reproduce the admission boundary, first use `--capture-admission` with the
original producer checkout and pre-episode inputs. This mode stops immediately
after the writing manifest is committed and fails if generation or synthesis
already ran. Pass its `restore.json` and `admission.dump` as `--state` and
`--dump` to both complete replays, without that flag. The capture is a fixture,
not an equivalence result. Retain the immutable object directory until both
replays have finished. Keep outputs on the same volume for hard-linking.

Source preflight uses a synthetic DNS answer for recorded hosts. The replay
substitutes external responses and extraction outputs. Python host lookups,
Internet socket connections and both HTTP clients are blocked. The replay also
disables [ONNX telemetry](https://github.com/microsoft/onnxruntime/blob/main/docs/Privacy.md)
before native initialization. On macOS the worker and its children run with
outbound IP connections denied by the OS. On other hosts run the offline worker
in an isolated network namespace to enforce the same boundary on native code. Retrieval
inference, tools, SQL, storage, decoding, master assembly and export run normally.
Local model assets must already be available. Do not load credentials.

The replay checks the research request, operation sequence and polling job IDs.
A post-admission state (`"writing_admitted": true`) forbids any research dispatch.
Every native generation/count request is compared before a retained answer can be
consumed. Run and invocation UUIDs and opaque catalog/result version identifiers
are normalized. Content, instructions, tools and other request parameters must
agree. Final script identity and WAV bytes must match. The comparison also
covers document digests, source selectors, resolved evidence, review outputs,
per-turn counts and usage, the research invoice state and token totals. Reallocated record and artifact UUIDs must have consistent bindings
throughout the export. All saved speech requests must match in order. A completed
resume must consume no more responses.

Outputs include SQL call-site/phase metrics, object traffic, peak RSS, the equality
oracle, complete export, completed database dump and immutable object copy. The
additional `cold_outcome_read` phase is separate from complete-run totals. SQL counts
in `sql` are client executions. `pool_by_phase` also counts connection checkouts
and actual driver health checks, including their duration in nanoseconds. These
can make a round trip even when the driver sends an empty statement that does
not enter SQL statistics. The handoff probe includes these counters in
`sql_by_phase`. `server_sql` separately reports PostgreSQL top-level
and nested statements (including function/trigger SQL), rows, buffers, temporary
traffic and WAL. The observer uses a separate untracked connection; it never resets
statistics. Eviction or reset invalidates the measurement. Top-level time and buffer
metrics include nested work: do not add them to the nested totals. Phase snapshots
are inclusive and can overlap. `completed_operation` ends after the completed
resume, before the additional cold read; `overall` covers the entire measured worker.
Elapsed time excludes paid provider latency; peak RSS units in this report are macOS
bytes. A failed or interrupted run is not a qualification result. Its profile and
failure log are retained, but its temporary database is stopped and removed.
