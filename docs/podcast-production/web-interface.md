# Web interface implementation

## Scope and ownership

`design/ui-mockup/` is the visual reference, preserved unchanged. The application
lives in `frontend/`; feature components use shared layout, forms, dialogs and
media controls. React owns UI state, TanStack Query owns server state, and the
HTTP client owns transport errors. PostgreSQL is authoritative; browser storage
is only for an unsent brief. No synthetic progress, charges, playback or success.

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
3. Add an HTTP adapter and a single fenced background command consumer. A browser
   disconnect cannot cancel a submitted operation. Interrupted jobs need explicit
   resumption; the worker never blindly repeats an uncertain paid request.
4. Implement the shell, library, show editor, composer, episode tabs and account.
5. Bind actual WAV playback, findings, repairs, acceptance and downloads to the
   exact episode revision. Serve media with HTTP ranges and fresh authorization.
6. Check API authorization, concurrency, restart and idempotency; check UI empty,
   error, pending, ready and accepted states; compare desktop/mobile to prototype.
7. Record measurements, checks and remaining gaps here; commit only owned files.

## Capability boundary

Supported: persistent shows and immutable revisions; audience and target duration;
operator-provisioned solo/dialogue profiles and hosts; episode preparation and
explicit start/resume; pause; archive/restore; actual production status/history;
accepted script; audio recognition findings; contextual repair of confirmed
findings; final acceptance; WAV, script and acceptance downloads.

Deferred: registration/login and teams, payments/subscriptions, notifications,
monthly spending limits, arbitrary voice catalog/samples, independent language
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
A process restart marks claimed commands interrupted and keeps queued commands.
A second consumer for the same actor/project fails startup. A dead consumer is
reported by episode reads and blocks new command submission.

## Verification

[Interface verification and measurements](../../evals/reports/2026-12-01-web-interface.md)
records the native HTTP tests, browser checks, complete-operation measurements and
remaining limits. No live paid generation was used for interface validation.
