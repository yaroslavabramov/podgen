# Implementation and qualification plan

The roadmap describes the work needed to release a complete, listenable episode. The [episode CLI](episode-production.md) already connects hosted research, planning, writing, independent reviews and assembly. A new capability reaches a release milestone only when the associated end-to-end case succeeds under its pinned conditions.

## Backend release work order

The [hosted API](hosted-api.md) and [current execution state](current-execution-state.md)
describe the running product. The [launch checklist](#launch-decisions-and-live-verification)
covers decisions and checks that require a real deployment.

### A. Storage, authorization and SQL

- [x] Store role and turn state with their results and reported usage.
- [x] Bind sources when admitted to a run. Resume from the last input
  saved for each step.
- [x] Authenticate workspace actions in the API. Keep worker input references
  and private storage scoped to the admitted job.
- [x] Keep one queue: the web command row owns job status; Procrastinate delivers
  it through its public API. Retry refused or unacknowledged requests on resume.
- [x] Check access per record (role, private archive, catalog publication) and
  collect run dependencies with one recursive query. No source withdrawals or
  evaluator audience. [Measurements](../../evals/reports/hosted.md#simplified-architecture)
- [x] Keep only the production writing path (`production/1`, projection V9,
  independent readings).
- [ ] Verify a complete order with real providers and the deployment's object
  store before release. Exercise interruption, resumption, playback and acceptance.

### B. Hosted platform

Keep one Python codebase. Deploy the API and worker processes independently.
PostgreSQL owns durable commands and progress. Private object storage holds
large payloads. The following order keeps paid dispatch disabled until the
account, storage, queue and provider limits work together.

- [x] **B1. Define the API and account boundary.** Specify session, workspace,
  show, episode, preview, progress, pause, resume, playback and error contracts
  in the existing FastAPI schema. Cover idempotency and revision conflicts.
  Replace the [installation-wide actor](../../backend/src/podgen/web/app.py)
  in hosted mode with verified identity, revocable sessions and request-scoped
  project access. Provision a personal project and eligible profiles once per
  account. Test concurrent sign-up, logout, suspension and session expiry.
- [x] **B2. Enforce permissions end to end.** Map owner, editor and viewer actions
  with generation available to owners and editors. Keep private archives separate. Resolve the
  current creator-only filters on shows and episode runs explicitly. Preserve
  the initiating actor for audit. Test two users in one workspace and two
  unrelated workspaces, including direct IDs, history, samples, downloads,
  queued jobs and membership removal. Private archives stay owner/operator only.
- [x] **B3. Share storage across hosts.** Use the existing S3 adapter for hosted
  objects. Replace local path assumptions for audio, previews and voice samples
  with authorized range reads. Verify checksums and revision binding. Define
  retention for temporary files, failed uploads, shared objects, archives and
  backups. Test interruption, deletion and restore across separate hosts.
- [x] **B4. Separate execution from HTTP.** The API commits the order and its
  Procrastinate job atomically. Dedicated consumers handle production, voice
  previews and short operations. Check restart, duplicate delivery, graceful
  shutdown and cancellation against PostgreSQL. See [worker lifecycle](web-interface.md#worker-lifecycle).
- [x] **B5. Bound provider work.** Preserve server limits, explicit retries
  after confirmed refusals, unique physical request IDs and the global stop
  switch. Test worker loss, repeated delivery and recovery from saved receipts.
  Owners and editors can launch work. Viewers have read access. See the
  [editor order and retry checks](../../evals/reports/hosted.md#first-playback-and-retries).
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
- [ ] Connect the hosted client and check login, workspace switching, launch,
  progress, playback, repair, acceptance and logout through the public proxy.
- [ ] Approve provider profiles and technical limits. Test
  a complete episode with real providers under an approved cap.
  Repeat the mixed workload on deployment hardware. Open access gradually
  within measured capacity.

## Milestones and work packages

| Milestone | Objective and evidence |
| --- | --- |
| M0 — Contracts and measurement | Durable identity, frozen evaluation cases and reproducible requests. Reference answers stay out of generation inputs. |
| M1 — Whole-episode quality | Compare complete scripts and actual audio from the same expert dossier. Calibrate the reviewers and evaluate the findings against human listening. |
| M2 — Independent production | Start from a topic, perform research, repair substantive gaps and produce an episode with the same access granted to the baseline. |
| M3 — Reliable user workflow | Exercise revisions, cancellation, resume, review, playback and export through real application boundaries. |
| M4 — Qualification | Establish which languages, formats, durations, models and voices pass the agreed criteria on held-out cases. Exercise membership removal and restore. |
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
| WP-12 | Operations and isolation. Exercise membership removal, deletion, restart, backup, restore and project isolation. |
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
| AC-14 | Crashes around upload, transaction commit, integration and acceptance recover without dangling references or duplicate chapters. |
| AC-15 | Cancellation, UI reconnect and resume respect mutation identity and prevent late adoption. |
| AC-16 | Editing the script or policy during release assembly cannot produce a mixed-version release. |
| AC-17 | Reference answers and private originals never enter prompts, retrieval or exports of other workspaces. |
| AC-18 | Blind listeners compare the dialogue alternatives on equal briefs, dossiers and plans, including a professional reference where possible. |
| AC-19 | A user can listen, correct and export a complete episode in each advertised language and format. |
| AC-20 | Deploy, outage, restore and rollback preserve the user's original intent, entitlement and pinned behavior. |
