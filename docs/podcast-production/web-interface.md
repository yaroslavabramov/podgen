# Web interface implementation

This page describes the bundled local client and shared production workflow.
For multi-user sessions, workspace URLs and command confirmation see the
[hosted API](hosted-api.md) and [deployment guide](hosted-deployment.md).

## Scope and ownership

`design/ui-mockup/` is the visual reference, preserved unchanged. The application
lives in `frontend/`; feature components use shared layout, forms, dialogs and
media controls. React owns UI state, TanStack Query owns server state, and the
HTTP client owns transport errors. PostgreSQL is authoritative; browser storage
contains only an unsent brief and provisional listening-check answers. No synthetic progress, charges, playback or success.

The HTTP adapter lives in `podgen.web`. It owns show revisions, episode membership,
archival and durable command submission. Existing production services exclusively
own research, writing, paid calls, repair, acceptance and recovery. New episodes
pin a show revision and an operator-provisioned production preset. Editing a show
never changes a running episode. Stale edits and mismatched master revisions fail.

The initial deployment is a loopback-only local operator application for one
configured actor/project. Existing project authorization is checked on each read
and mutation. It is not internet-facing account authentication. API credentials
and raw production profiles are never sent to the browser. Same-origin mutation
checks and a per-process CSRF token protect local actions.

## Implementation order

1. Freeze design reference and list supported capabilities.
2. Add versioned show persistence, bounded episode reads and durable commands.
3. Separate HTTP admission from worker execution. A browser disconnect cannot
   cancel a submitted operation. Interrupted jobs need explicit resumption.
4. Implement the shell, library, show editor, composer, episode tabs and account.
5. Bind actual WAV playback, findings, repairs, acceptance and downloads to the
   exact episode revision. Serve media with HTTP ranges and fresh authorization.
6. Check API authorization, concurrency, restart and idempotency; check UI empty,
   error, pending, ready and accepted states; compare desktop/mobile to prototype.
7. Record measurements, checks and remaining gaps here; commit only owned files.

## Capability boundary

Supported: persistent shows and immutable revisions; audience and target duration;
operator-provisioned solo/dialogue profiles; editable names, host roles, manners and
relationships with suggestions; Gemini voice discovery, confirmed samples and
native conversation auditions (see [casting ownership](show-casting.md)); episode preparation and
explicit start/resume; pause; archive/restore; actual production status/history;
accepted script; audio recognition findings; contextual repair of confirmed
findings; final acceptance; WAV, script and acceptance downloads.

An installation can offer higher limits for long episodes. Set the optional
`long_episode_limits` alongside `id`, `name` and `configuration` in the preset.
The local installation uses the following values.

```json
{"min_minutes":60,"max_research_jobs":5,"writing_max_cost_usd":"10.00"}
```

The composer displays the offer before generation and submits both limits
explicitly. A manually entered writing budget takes precedence. The dollar
ceiling covers planning, writing and their reviews together. Research and audio
are separate. One initial report and up to four follow-ups share the five jobs
across the entire episode, including fact checking. Polling a job consumes no
additional slot. The server enforces the research maximum for that duration.

Clients omitting these fields use the original preset values. The offer does
not change show revision identity. Each prepared episode pins the actual
limits in its configuration. Retrying its exact request reuses those limits even
after an offer changes. An altered configuration requires a new episode ID.

A writing budget stop shows the exact stage, the writing run’s recorded cost,
the stage ceiling and the current writing ceiling. From Progress, **Raise budget
and continue** accepts a larger absolute USD ceiling. The worker authorizes one
proven unsent request under the episode and writing leases. It resumes the same
writing run with completed work retained. The ceiling and recorded cost apply to
that writing run. Hosted research and audio keep their separate accounting.

Deferred: registration/login and teams, payments/subscriptions, notifications,
monthly spending limits, catalogs for other synthesis providers, independent language
qualification, style/policy/lexicon controls, strict-duration guarantees, user
plan/script approval, arbitrary text/intonation editing, source uploads and
supplied-only research, share links, publication, MP3/captions/chapters/show notes.
These controls must explain unavailability, never simulate success. Existing
runtime accounting remains authoritative; no invented cost estimates or totals.

## Acceptance and verification

No paid generation is part of interface validation. Exercise adapters with injected
transports and isolated test databases. Keep regression cases in tests, never tmp.
Verify persistence after reload, stale writes, duplicate command IDs, foreign
references, concurrent commands, denied cross-origin mutations, master version
conflicts, range playback and download filenames. The final report must distinguish
verified offline paths from untested provider generation.

## Delivered implementation

- `frontend/src/app`: routing, error boundary and responsive shell.
- `frontend/src/components`: shared surfaces, forms, dialogs, status and feedback.
- `frontend/src/features`: library, show editor, composer, episode views and account.
- `frontend/src/lib`: typed transport, server queries, formatting and form lifetime.
- `frontend/src/styles/reference`: the visual reference split into focused stylesheets
  without changing its cascade; application-only responsive rules stay separate.
- `podgen.web`: contracts/configuration, PostgreSQL store, preparation adapter,
  command validation, fenced consumer, retained content views and HTTP routes.
- Migration 0037 owns only web tables/indexes. Domain and provider behavior remain
  in the existing production owners. Prototype files are unchanged.

The local setup and operating instructions are in `frontend/README.md`. Existing
production configurations can be provisioned without a provider call using
`podgen.web_setup_cli`; it enables the current CLI's recognition default for new
presets without altering the archived episode. Actual new generation still needs
an explicit UI confirmation and enabled paid actions on the installation.

Search/filtering runs in PostgreSQL before keyset pagination. Episode listing is
bounded to 50 items; history to 100. A show catalog is currently bounded to 200
shows per operator; creation beyond that contract fails explicitly. Larger catalogs
need a separate paginated catalog workflow.

## Worker lifecycle

Run `podgen.web_worker_cli` separately from the HTTP process. Each worker
advertises its enabled capabilities through shared advisory locks on a direct
PostgreSQL session. Procrastinate registers worker IDs and heartbeats. The
advisory locks identify which project and capabilities the worker serves.
A disconnect releases the locks. Session pooling is compatible. Transaction
pooling cannot preserve these locks. New admissions check the appropriate worker
capability. Exact retries return the existing job even when workers are offline.

Nested journals and concurrent document downloads in one command share an
autocommit lock session. A duplicate key within the command still conflicts.
Other commands have separate sessions. Short reads and writes use the
application pool. Writing admission shares a read-only snapshot across
evaluation and generation with independent authorization facts. Remote
object I/O releases the snapshot and clears both sets of facts.

Procrastinate 3.12.0 owns delivery, scheduling, worker heartbeats
and concurrency on the same PostgreSQL database. `web_commands` and
`web_auditions` retain the authorized request, progress and outcome. A
[trigger](../../backend/migrations/versions/0063_delivery_scope.py) binds a new
delivery ID in the transaction that admits or defers work. No request text,
credentials or customer identity travels in task arguments. Cancellation
removes a pending delivery. A stale ID cannot activate a later confirmation.

[Workers](../../backend/src/podgen/web/jobs/delivery.py) consume the oldest
eligible delivery at equal priority. Busy projects can have consecutive turns.
Generation and previews each have a separate mutex per project. Acceptance
and research polling share a mutex per episode, so another episode can be
accepted while generation runs or is paused. Delayed jobs yield until due.
A reserved slot handles acceptance and polling. Up to three generation
slots are split between episodes and previews. Each consumer polls once
per second through the stock Psycopg connector. Each handoff waits for
the previous task to release its mutex and the next consumer to poll.

Only a queued operation matching the current delivery can start work.
Procrastinate waits two seconds between admission attempts during a spending
pause. A transient database failure can retry up to three times within the
delivery attempt budget. A permanent SQL error interrupts admission immediately.
Progress, dispatch, production writes and settlement
lock the native delivery and verify its worker ID in the writing transaction.
Graceful shutdown lets Procrastinate drain the tasks and maintain its heartbeat.

Every 30 seconds a worker asks Procrastinate to prune workers silent for
30 seconds. For queued operations recovery calls Procrastinate's retry function.
The ID stays the same and the attempt number advances. Each worker
[acknowledgement](../../backend/src/podgen/web/jobs/acknowledgement.py)
locks the matching delivery, worker ID and attempt in the same statement
that finishes or retries the job. A late acknowledgement changes nothing.
Drain all older consumers before deploying this change, since they can
acknowledge by ID alone.
A started operation without a live delivery becomes interrupted. Restart
requires explicit user action. A preview needs fresh confirmation. Reconcile
uncertain provider submissions before any retry.

A pending research response returns the same command to the queue after a
15-second delay. The next attempt checks the new episode revision, keeps the
admitted payload and reopens the existing research job. No slot waits on the
poll interval. A terminal observation marks the original command ready in the
same transaction. Only a production slot can consume it. Pause atomically cancels queued work or requests a stop at the
next dispatch boundary. A later pause also invalidates a claimed resume that
has yet to enter the production coordinator.

The API checks workspace membership when it accepts work. Changing a member's
role or suspending an account advances the affected membership revisions. In
that transaction PostgreSQL interrupts the previous revision's active commands
and auditions. Procrastinate cancels queued deliveries. A running delivery loses
permission to start the next action or publish a result. A request already sent
can still return a receipt. Session logout alone leaves accepted jobs intact.

## Verification

[Interface verification and measurements](../../evals/reports/operations.md#interface)
records the native HTTP tests, browser checks, complete-operation measurements and
remaining limits. No live paid generation was used for interface validation.

## Product projections and media ownership

The web layer owns presentation, never canonical production state. `active` means
an actual queued/running web command or the coordinator's live advisory lease;
a saved `running`/`needs_attention` head alone is not activity. Historical stopped
attempts do not enter Needs You. Only verified recordings awaiting acceptance and
failed explicit web commands do. The API supplies `needs_attention` for both the
list and its filters. A queued repair stays active until it settles. The browser
polls the active feed and refreshes history when its membership changes. No historical run is silently accepted, resumed,
merged with another run, or assigned to a fabricated show.

History projects first production milestones, recording updates and explicit
pause/resume/acceptance decisions from the retained journal. Retry codes and
repeated internal transitions stay in the archive. It paginates milestones rather
than filtering already paginated raw events.

`editorial.py` owns independent plan/script reads. A final local script repair can
reuse its episode's earlier approved plan. A retained draft remains readable and
is labelled Draft. A plan failure cannot prevent the script endpoint from loading.
`sources.py` projects the acquired research packet's titles, origin URLs and
availability; it does not claim full reading or on-air citation from acquisition.
No document bodies or provider transport annotations are added to the catalog.

`media.py` resolves the exact authorized audio subject before every public read.
Migration 0038 owns immutable RMS derivatives keyed by project, audio SHA-256 and
versioned algorithm. Concurrent derivation is serialized per content key. Waveform
construction reads at most 65,536 PCM frames at once, retains 256 bins, and invokes
no provider. Cached peaks never cache access or episode membership. Transcript
positions come only from the current master's saved script timeline; missing
positions remain absent. Editorial act/chapter timestamps are not invented from
planned durations. Archived masters without that timeline remain playable.

Input expansion is constraint metadata, not a new model-use grant. Evaluators may
refresh an old archive's constraints after a source becomes evaluator-only;
binding/admission still explicitly authorizes all generation conditions in the
same transaction. Revocation still closes reads. No source classification or
archived request is changed to make an episode displayable.

### One-click episode launch and episode-specific host roles

The composer submits `POST /api/episodes/start`. That action owns provider-free
preparation, exact show/episode binding and admission of one deterministic durable
`run` command. A per-run admission lock serializes double clicks independently of
the production execution lock. Enqueueing rechecks write authorization after
preparation. A network replay verifies the frozen configuration and reuses its
original command; once a command exists it does not reopen a research child that
may already be executing. New one-click launches commit the episode and command
together. An admission failure leaves no new runnable
command. The worker prepares the deterministic research child on first use.
Explicit local preparation still supports inspecting that child before launch.

A two-host composer selects one stable `host-1`/`host-2` identity as storyteller.
The compiler applies the roles to a copy of the saved cast for this episode, leaving
names, voices, characters, relationship and saved show revision unchanged. Listener
knowledge boundaries are compiled through the existing host contract. The resulting
configuration and host revision are frozen normally. Solo shows omit the selector.

Generate episode is the initial paid action, with no second preparation/start or
confirmation screen. Existing prepared episodes can also be launched directly.
Recovery and repair retain their existing controls. Local deployments must enable
`--enable-paid-actions`; disabled installations visibly disable composer launch.


### Guided listening review

The listening-check card follows the prototype: one passage, bounded playback,
exact script context and highlighted selection, yes/no verdicts, previous/skip,
review progress and a summary before contextual repair. Space controls playback;
Y/N answer without intercepting form or dialog input. A single audio element
serves full-episode playback and previews; seeking the full player removes the
preview boundary. Preview/navigation invokes no provider and creates no audio.

`review/` owns passage projection, playback request contracts and provisional UI
answers. Browser progress keeps one current master per actor/project/episode and review kind,
with audio SHA-256 in its value. A replacement master ignores prior answers;
browser storage failure leaves review usable in memory. These answers are neither
canonical audio judgments nor acceptance records and do not synchronize devices.
Only an explicitly confirmed repair command persists the selected defects through
the existing authorized, revision-checked server path. Accepted masters are read-only.

The findings projection exposes compact `script_spans` from existing retained
selectors. It performs no additional archive or SQL read. Source offsets count
Unicode code points and the view converts them to UTF-16 before highlighting.
This preserves exact speaker/context even when archived masters lack transcript
timestamps. Audio ranges remain recognizer hypotheses; text positions never invent
acoustic timing. Missing spans fall back to saved timing or the expected words.

After a replacement, old findings never seek the new master. Existing repair
results are displayed; this change does not add arbitrary line editing or a new
automatic full-master listening check after repair. See the
[verification report](../../evals/reports/operations.md#listening).


### Review of new takes

After contextual repair, the current master's retained edits supply exact inserted
frame ranges and script spans. The same guided card switches to **Check the new
takes** and reviews only those replacements. Playback includes retained context
on both sides and is bound to the replacement's audio SHA. The native master
record ID additionally identifies the review round, because different takes may
produce identical audio bytes. Recognition's target check is not the listener's
verdict; no automatic “Checked” badge substitutes for a human answer.

A rejected replacement can be submitted through the existing paid repair command.
`repair_targets.py` validates the selected IDs against the latest master's saved
replacement groups. The native V2 proposal uses the midpoint of its exact timeline
group and replaces that whole group; it never reuses an old recognizer range on
new audio. Proposal identity is versioned by current master and original candidate.
The existing journal lease, immutable approval, receipt recovery, command revision
checks and idempotency own execution. There is no new full-master recognition pass
or change to production writing. Playback/decisions incur no provider calls.
