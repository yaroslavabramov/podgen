# Implementation and qualification plan

The roadmap describes the work needed to release a complete, listenable episode. The [episode CLI](episode-production.md) already connects hosted research, planning, writing, independent reviews and assembly. A new capability reaches a release milestone only when the associated end-to-end case succeeds under its pinned conditions.

## Backend release work order

Start at the first unchecked item. The frontend can build against the
[hosted API](hosted-api.md) and export its OpenAPI schema offline. Keep the
production engine, prompts, saved requests and local CLI compatible.

For changes to a completed item, run the relevant checks again. Record the
comparison, decision and limits in [engine measurements](../../evals/reports/operations.md)
or [hosted qualification](../../evals/reports/hosted.md). Keep private traces
and replays out of Git. The [launch checklist](#launch-decisions-and-live-verification)
tracks external decisions and checks that require a real deployment.

The [hosted journey](../../evals/reports/hosted.md#cost-of-one-hosted-order)
is the outer measurement boundary. The retained recording starts after research.
The two fixtures answer different questions. A constant cost as history grows can
still be excessive. Qualify both the work per action and its growth. Treat an
unchanged provider response, a request for more evidence and a restart as
different operations, even when they wake the same worker.

### A. Storage, authorization and SQL

- [ ] **A1. Reproduce and attribute the whole operation.** Extend the existing
  [probe](../../backend/benchmarks/episode_operation_probe.py) with repeatable
  zero, one, two and four follow-up cases using shared fixtures. Separate test
  setup, real HTTP preparation, each return to writing, assembly, completed
  resume and export. Count model and tool turns separately. Add a control that
  appends an unrelated revision between identical reads without another model
  turn. Compare a fresh database with a populated one. Freeze the measurement
  boundaries and query budgets before changing code. Include the API and worker
  from sign-in to accepted download, with actual command claims and settlement.
- [ ] **A2. Define what can change.** Trace admission, research, retrieval,
  writing, recording, playback and recovery through [persistence](full-operation-persistence.md).
  For each stored fact identify its writer, readers, lifetime, transaction,
  lock and recovery source. Separate immutable bytes and references, rebuildable
  dependency lists, live access decisions and durable paid operations. Trace
  every project version change, including revalidation, catalog links, privacy
  changes and withdrawal. Turn the resulting access matrix into tests for read,
  model use and publication, including older archives and concurrent revocation.
- [x] **A3. Stop rebuilding unchanged inputs.** In [execution inputs](../../backend/src/podgen/persistence/execution/inputs.py)
  and [live checks](../../backend/src/podgen/persistence/execution/live_query.py),
  track changes that can alter a bound dependency list separately from project
  revision ordering. Keep quality history and write serialization intact. Refresh
  affected sets in bounded batches, including inherited and cross-project inputs.
  Compare decisions with a full rebuild. An unrelated append must cause zero
  rebuilds or resource rewrites for existing sets. A changed dependency must
  take effect before the next affected read or action.
- [x] **A4. Share reads within a transaction.** Follow [research publication](../../backend/src/podgen/persistence/runtime_records.py)
  through both evaluation and generation checks. Load common role, artifact,
  runtime and blob facts once in a stable snapshot. Evaluate each purpose and
  binding separately. Preserve lock strength and invalidate on relevant writes.
  Check fresh access at public reads, dispatch and publication. Release snapshots
  before remote I/O. Account for every remaining repeated read in the measured
  paths, including locks and reads after mutations.
- [x] **A5. Resume from recorded progress.** Trace [material restoration](../../backend/src/podgen/research/materials/resolver.py),
  [stage recovery](../../backend/src/podgen/runtime/evaluation/technical_recovery.py)
  and tool replay. Use [current descriptors](current-execution-state.md) and
  bounded reads for pending work, material additions and prior usage. Avoid
  reloading completed stages or rewalking old source bodies on each handoff.
  Compare each successive handoff at fixed relevant input size. Unrelated
  history must add no queries or unbounded scans to current-state reads.
- [x] **A6. Reduce the cost of each durable write.** Profile [checkpoint commits](private-execution-journal-v3.md),
  research receipts, blob publication and project lock contention separately.
  Batch related metadata and independent rows within their existing atomic
  boundaries. Keep durable intent before submission, exact count receipts,
  response capture, charge reconciliation and atomic progress updates. Race
  two writers, interrupt uploads and crash before and after each commit.
  Retry rolled-back database work only. Preserve uncertain submissions for
  reconciliation and never resubmit completed work.
- [ ] **A7. Qualify the complete change.** Run the comparisons below against the
  original revision and the combined candidate. Exercise migrations on populated
  copies, rebuild derived data from retained facts and rehearse rollback with
  in-flight episodes. Retire superseded paths once compatibility is verified.

- [ ] **A8. Change the cost per operation.** Use the
  [retained episode](../../evals/reports/operations.md#cost-before-changing-operation-boundaries)
  to aim for a tenfold reduction from 13,949 client statements. Measure
  checkpoint publication, source preparation, tool use and export together.
  Preserve live authorization, receipts and recovery. Check actual server work
  alongside calls. Run the complete replay on the integrated change.

#### Evidence required before B

1. Compare the same inputs and database snapshots, one heavy run at a time.
   Vary [source count](../../backend/benchmarks/test_episode_operation_scaling.py)
   (1, 8, 32), unrelated history (0, 128, 4,096) and concurrent writers in the
   same and different projects. Include [HTTP reads and playback](../../backend/benchmarks/web_interface/README.md).
2. Require fewer client statements and transactions on both baseline scenarios.
   Report the cost per additional handoff and per checkpoint. Check PostgreSQL
   work including triggers, rows, buffers, WAL and lock waits alongside repeated
   timings, object traffic, network calls and peak memory. Investigate regressions
   before accepting a smaller query count. Keep structural regression checks
   independent of local reports and wall-clock timings.
3. Run a [retained episode replay](../../backend/benchmarks/offline_episode_replay/README.md)
   with outbound requests blocked. Compare native requests, evidence, charges,
   accepted script and WAV bytes. Completed resume must issue zero new provider
   requests. Report missing replay inputs as an open check. Verify loss of access
   during a network wait, late responses, cancellation, private bytes and restore.

### B. Hosted platform

Keep one Python codebase. Deploy the API and worker processes independently.
PostgreSQL owns durable commands and progress. Private object storage holds
large payloads. The following order keeps paid dispatch disabled until the
account, storage, queue and spending checks work together.

- [x] **B1. Define the API and account boundary.** Specify session, workspace,
  show, episode, preview, progress, pause, resume, playback and error contracts
  in the existing FastAPI schema. Cover idempotency and revision conflicts.
  Replace the [installation-wide actor](../../backend/src/podgen/web/app.py)
  in hosted mode with verified identity, revocable sessions and request-scoped
  project access. Provision a personal project and eligible profiles once per
  account. Test concurrent sign-up, logout, suspension and session expiry.
- [x] **B2. Enforce permissions end to end.** Map owner, editor and viewer actions
  separately from spending, support and private archive access. Resolve the
  current creator-only filters on shows and episode runs explicitly. Preserve
  the initiating actor for audit. Test two users in one workspace and two
  unrelated workspaces, including direct IDs, history, samples, downloads,
  queued jobs and membership withdrawal. A customer role must never imply
  internal evaluator access.
- [x] **B3. Share storage across hosts.** Use the existing S3 adapter for hosted
  objects. Replace local path assumptions for audio, previews and voice samples
  with authorized range reads. Verify checksums and revision binding. Define
  retention for temporary files, failed uploads, shared objects, archives and
  backups. Test interruption, deletion and restore across separate hosts.
- [ ] **B4. Separate execution from HTTP.** Move the [consumer](../../backend/src/podgen/web/worker.py)
  out of API startup. Claim jobs across projects with bounded concurrency,
  per-project fairness and separate capacity for previews. Use renewable claims
  and reject stale completions. Persist the next poll time and release the worker
  while research is pending. A pending status check must not enter episode
  production, build a writing context, or advance the episode revision.
  Recheck permission, pause state and budget before
  dispatch. Test worker death, duplicate delivery, graceful shutdown, queued
  cancellation and recovery without racing another active worker.
- [x] **B5. Control spend.** Enforce server limits on research, writing,
  synthesis, previews and repairs. Reserve credit atomically with admission.
  Reconcile usage against provider receipts and keep uncertain amounts reserved.
  Separate customer charges from provider costs. Test concurrent requests for
  the last credit, retries, failed jobs, refunds and audited adjustments.
- [x] **B6. Rehearse release.** Set a tested concurrency limit from a mixed
  workload of long episodes, previews, status reads and playback. Record API
  latency percentiles, queue delay, throughput, database pool saturation, CPU,
  memory and disk limits per process. Test overload, rate limits, provider
  outages and a worker restart while the API serves requests. Deploy versioned
  containers with separate credentials, health checks, redacted logs and alerts.
  Rehearse backup restore, rollback and a switch to stop new paid work while
  preserving active receipts.

### Launch decisions and live verification

- [ ] Choose the deployment region, domain, identity provider and initial
  accounts. Configure the [deployment](hosted-deployment.md), network policy,
  secrets, alerts, [retention and backup recovery](blob-publication.md#retention-and-restore).
  Restore an isolated backup before allowing access.
- [ ] Connect the hosted client and check login, workspace switching, quoting,
  progress, playback, repair, acceptance and logout through the public proxy.
- [ ] Approve provider profiles, spending limits and pilot credit prices. Test
  a funded order and its settlement with real providers under an approved cap.
  Repeat the mixed workload on deployment hardware. Open access gradually
  within measured capacity.
- [ ] Choose commercial pricing and a payment provider before enabling
  checkout. Implement and verify payment reconciliation, including duplicate
  and out-of-order notifications, before taking payments.

## Milestones and work packages

| Milestone | Objective and evidence |
| --- | --- |
| M0 — Contracts and measurement | Durable identity, frozen evaluation cases, reproducible requests and separation of evaluator-only data. |
| M1 — Whole-episode quality | Compare complete scripts and actual audio from the same expert dossier. Calibrate the reviewers and evaluate the findings against human listening. |
| M2 — Independent production | Start from a topic, perform research, repair substantive gaps and produce an episode with the same access granted to the baseline. |
| M3 — Reliable user workflow | Exercise revisions, cancellation, resume, review, playback and export through real application boundaries. |
| M4 — Qualification | Establish which languages, formats, durations, models and voices pass the agreed criteria on held-out cases. Exercise access withdrawal and restore. |
| M5 — Cutover | New work selects qualified profiles, old work remains reproducible, and rollback is tested against in-flight runs. |

| Package | Responsibility and exit criterion |
| --- | --- |
| WP-01 | Domain and persistence. Shared identities, canonical hashes and selectors round-trip intact across languages. |
| WP-02 | Corpus and evaluation runner. Separate development material and hidden annotations. Reproduce the evaluated inputs and blind the comparison. |
| WP-03 | Model gateway, context compiler and tools. Record exact requests and outcomes. Distinguish counted, dispatched, refused and uncertain work. |
| WP-04 | Ingest and retrieval. Bind quotations to retained revisions and demonstrate correct ranges for difficult HTML, PDFs, charts and scans. |
| WP-05 | Verification. Detect consequential errors, distinguish alternatives from contradictions and tie a decision to the script that was read. |
| WP-06 | Story and writing. Compare whole and act-based drafts, revisions and continuity from the actual words. |
| WP-07 | Audio. Render complete scripts, measure actual speech, audition joins and recover a local defect without regenerating unrelated speech. |
| WP-08 | Research and editorial integration. Admit material discovered during a task and resolve a targeted question in the same editorial story. |
| WP-09 | Durable execution. Retry and cancellation preserve paid work, exact bindings and one adopted outcome under concurrency. |
| WP-10 | Release and invalidation. Assemble one compatible version set and re-evaluate current eligibility after later changes. |
| WP-11 | User interface. A user can request an episode, inspect progress, listen, request a correction and export it without managing agents. |
| WP-12 | Operations and isolation. Exercise withdrawal, deletion, restart, backup, restore and project isolation. |
| WP-13 | Qualification. Establish final quality, cost, reliability and supported combinations on held-out episodes. |
| WP-14 | Cutover. Rehearse rollout and rollback with old and new saved operations. |

### Delivery dependencies

Evaluation and the model gateway both depend on the domain contracts. Source acquisition follows the gateway. Source work enables the verification and writing branches. Audio needs both. Editorial research integration needs source access and a working writing path. Durable execution builds on the model gateway. Release assembly depends on verification, audio and durable execution. The user workflow builds on release. Operations builds on the execution layer.

Qualification combines the evaluation harness, independent editorial research, the user workflow and operational recovery. Cutover follows qualification of the specific configurations offered to users.

## Experiments that decide the architecture

| Experiment | Controlled comparison |
| --- | --- |
| EXP-01 | Change one role's model, assignment or tools while preserving its inputs and downstream assessment. Inspect the actual wire request. |
| EXP-02 | Vary extraction and retrieval on the same documents. Verify original anchors and downstream factual judgments. |
| EXP-03 | Compare sequential and independent research workers on the same questions, corpus and source access. |
| EXP-04 | Compare whole-draft and act-based writing. For dialogue also compare direct writing, direct writing with revision and adaptation of researched prose. Include the [recorded conversation](dialogue-recording.md) of two host agents working from the plan and research. Use blind listening, whole-episode coherence and a professional reference where available. |
| EXP-05 | Compare voice, provider, conditioning and boundaries on the same speech. Listen to joined passages and full episodes. |
| EXP-06 | Calibrate evaluators on known real defects, clean controls and harmless variation. Include false-positive and missed-error rates. |
| EXP-07 | Compare the full product to a strong model with simple tools, matching assignment, source access and independent final QA. Give both writers an expert dossier only in the separate writing experiment. |
| EXP-08 | Interrupt work around dispatch, storage, adoption and release. Verify resumability, actual charges and the consistency of public output. |

Record the baseline, exact configuration, all attempts, relevant cost and resources, the observed difference, and what remains unverified. If a simpler pipeline wins, retain the data and recovery guarantees while simplifying editorial orchestration.

## End-to-end acceptance

| Case | Behavior to verify |
| --- | --- |
| AC-01 | The final paragraph, Unicode ranges and canonical hashes survive every interface. Oversize input returns an explicit failure. |
| AC-02 | A foreign project reference, forged catalog kind or private voice reference cannot expose another project's material. |
| AC-03 | Removing an unsupported claim ends its active quality dependency after review. Historical provenance and privacy restrictions survive. |
| AC-04 | Discovery, acquisition and model-visible delivery are distinct. Cancellation between reading and sending cannot invent a receipt. |
| AC-05 | A lost acknowledgement, duplicate action or late reply yields one adopted result with honest accounting of uncertainty. |
| AC-06 | Incorrect OCR, a table with a lost unit and an ambiguous quotation lead back to inspection of the original. |
| AC-07 | Contradictory accounts, copies and later discoveries can change an important scene without giving its actors hindsight. |
| AC-08 | A causal explanation present only in a stage direction fails a cold reading of the spoken text. |
| AC-09 | A factual correction preserves a useful callback and verifies both the removal of a placeholder and resolution of a material request. |
| AC-10 | An invented host memory is repaired. A genuine unknown remains audible to the degree necessary for the argument. |
| AC-11 | A long dialogue can exceed the output window, resume a partial act, reorder acts and recompute continuity without duplicating turns. |
| AC-12 | A reported audio defect produces an exact proposal. Changing the source interval invalidates its prior approval. |
| AC-13 | Splicing rejects a different master. A changed interval length updates the timeline, rejoins both sides and retains the original. |
| AC-14 | Crashes around upload, transaction commit, outbox, integration and acceptance recover without dangling references or duplicate chapters. |
| AC-15 | Cancellation, UI reconnect and resume respect mutation identity and prevent late adoption. |
| AC-16 | Editing the script or policy during release assembly cannot produce a mixed-version release. |
| AC-17 | Withdrawing evaluator annotations or private originals also removes them from prompts, retrieval, exports and restored systems. |
| AC-18 | Blind listeners compare the dialogue alternatives on equal briefs, dossiers and plans, including a professional reference where possible. |
| AC-19 | A user can listen, correct and export a complete episode in each advertised language and format. |
| AC-20 | Deploy, outage, restore and rollback preserve the user's original intent, entitlement and pinned behavior. |
