# Show casting and auditions

Web casting owns editable names, voice selections, manner presets, roles and the
relationship of the pair. The writing host contract continues to own model-facing
roles, knowledge boundaries and immutable host revisions. Names are display data;
stable speaker IDs never change when a person is renamed or swaps roles. Editing
creates a new show revision; existing episodes retain their pinned configuration.

New casts inherit provisioned names and voices, with neutral manner and relationship
suggestions. Legacy role assignments and host names embedded in prose are not
carried into new editable defaults; swapping roles or renaming cannot leave a
contradictory seed description. Saved custom prose remains exact user data.
Presets fill an editable description. An edited description has no preset ID.
The listener hears the story for the first time regardless of manner or voice.
Provider voice identity never enters manner text. Voice catalog adapters expose
compatible prebuilt voices; browsing never generates speech. Gemini prebuilt voices
have no provider-supplied audio. The operator prepares shared samples once using
native durable receipts. Listening reads already published audio, without generation
or a price confirmation. Provider credentials and raw responses stay on the server. Each public
read and mutation authorizes the current project/operator, independently of saved
catalog metadata. Provider failures retain the draft and return actionable errors.

Auditions are durable jobs, independent of shows so new unsaved casts can be tried.
They use a labelled fictional sample story, native editorial preparation, the same
recorded conversation and independent readings as episodes, then the existing
synthesis/assembly owners. No research provider is used. Requests pin exact cast,
story, model profiles, instructions and budgets before confirmation. Native journals own preparation locks as well as execution. Simultaneous
preparation can return a temporary busy conflict; retrying returns the same pinned
quote, without generation or another lock owner. Replaying a
request reuses its native journals and paid receipts. Unknown outcomes never
resubmit automatically. Interrupted jobs require explicit continuation. A failed
reading or incomplete audio cannot become a completed audition. Saving a show
never starts an audition or requires buying one.

The [separate worker](web-interface.md#worker-lifecycle) has dedicated audition
capacity. Cancellation is available while queued. An interrupted or cancelled
audition needs a fresh confirmation before another claim.
Results belong to the actor/project and remain comparable after edits/reloads.
A result is marked current only when its cast/preset identity matches the draft.
No production prompt is modified by this feature. Production scripts use
`output_language`; editable descriptions are data, not system instructions.

Qualification: no live paid generation without a separate explicit request.
Test complete native paths with injected transports, concurrency, interruption,
revocation and exact configuration reuse. Measure SQL, object/network work and
memory for a complete audition and reuse. Keep raw measurements in tmp and
conclusions in evals/reports.

[Qualification and remaining limits](../../evals/reports/operations.md#casting).

## Prebuilt catalog sample ownership

Catalog samples are installation content, provisioned by the operator before
serving voices. Browsers never admit or start voice sample generation. They read
an immutable published blob through a freshly authorized range endpoint. Missing
samples show unavailable playback, without a paid fallback. Conversation auditions
remain separate user-initiated content.

`casting.samples` owns content/request identity and immutable publication; the
existing native voice-sample journal exclusively owns dispatch, budget, receipts,
unknown outcomes and processing. Keys include exact prepared provider request,
processing contract and loudness, excluding show/actor/preset names and prices.
By default, results stay in the operator project. A batch preflights the sum of
reservations for missing unique samples against an explicit operator budget;
completed work is skipped. Incomplete native journals resume their exact saved
configuration. Unknown outcomes never trigger another submit. No user-facing
queue or synthetic completion state is introduced.

### Publishing samples to hosted workspaces

Use a separate local-mode operator configuration. It must point to the hosted
PostgreSQL database and [private S3 bucket](blob-publication.md#hosted-storage-and-playback).
Its project must have no workspace and the configured actor must have the
`operator` role. Select compatible synthesis profiles and languages in its
presets. Use a dedicated, trusted database login with the `podgen_catalog`
group from the [service grants](../../backend/deploy/privileges.sql).
The group can append native audio receipts. It has no authority over customer
sessions, credits or job state. Grant the publisher temporary access to
the shared bucket and required speech credentials separately from either
runtime process. The hosted API
lists built-in Gemini voices and approved catalog entries without a provider key.

Run the following commands from the backend environment. The first discovers
voices and releases an already prepared catalog. A zero spending cap stops the
batch if new reservations are required. Only set a positive cap with an approved
budget. Omitting `--publish-catalog` prepares private project samples as before.

```sh
python -m podgen.web_voice_samples_cli --config operator.json --publish-catalog --max-cost-usd 0
python -m podgen.web_voice_samples_cli --config operator.json --revoke SAMPLE_KEY
```

The publication command prints each approved voice ID and its sample key. The
second command permanently withdraws one key. It requires PostgreSQL alone.
Rerunning publication skips withdrawn keys before budgeting. Once a complete
batch succeeds, the catalog links each approved native listening copy without
copying audio to tenant projects. Existing and new workspaces use these links
immediately. Every playback request rechecks the caller, the publisher's role,
the exact recording binding and withdrawals. Personal previews and unreleased
operator samples remain private.

## Language and host count

The editor exposes Language and One host / Two hosts independently. Internal
production presets remain pinned configuration, never user-facing labels. An
installation may explicitly enable language variants of its Gemini presets;
existing IDs and hashes remain unchanged. Derived variants have deterministic
versioned IDs and complete validated configurations (speech and recognition
language, compatible voices, no inherited cross-language duration measurement).
The editor preserves entered host names, manners and relationships when switching;
removed hosts are retained in the local edit session for restoring the pair.

Audio source language comes from the exact frozen writing manifest, carried by
its validated outcome descriptor without extra per-fragment queries. New English
requests use explicit transport/routing versions; archived Russian requests retain
their shapes. English discrepancy routing stays literal and conservative rather
than applying Russian morphology/phonetic equivalence. The same native owners
continue to own generation, verification, repair, receipts and recovery.

Catalog sample text and synthesis language follow the selected configuration.
English samples have separate content/request identities; existing Russian samples
are reused unchanged. Browsers only play prepared samples. The interface and
suggestion labels remain English, independently of episode output language.

## Audition history belongs to a draft or show

The editor allocates a show UUID before creation. That same UUID scopes audition
history and becomes the saved show's ID. Each new editor session gets a fresh UUID;
editing a saved show uses its existing ID. Query keys include the context. Switching
language or host count keeps membership in the same draft. Reloading an unsaved
form starts a new draft, as before; abandoned audition receipts remain retained.

`web_audition_contexts` owns durable actor/project-scoped membership, separate from
content identity in `web_auditions`. Preparing an exact existing sample only attaches
membership; it never changes its quote, instructions, native journal or paid work.
Membership is idempotent under concurrent attachment. Its write rechecks access
after preparation. History uses the context's ordered index and bounded audition
lookups; public reads still authorize the project freshly. Failed attachment can be
retried without regenerating content. Legacy samples stay retained and can be
reused by an explicit exact preparation; no show association is inferred from
similar settings. Migration 0043 adds membership without rewriting old requests.

## Short recording previews (version 2)

New HTTP admissions use `auditions.preview_preparation`, not the legacy episode
runner. The product owns one fictional scene and its complete prewritten plan
(`preview_scene`, 30–40 seconds). No planner, plan reviewer, editor, fact reader,
research provider or recognition operator is executed. Dialogue uses the existing
`execute_recording` operator and its exact production host prompts, model and
generation parameters. Solo uses the existing draft stage with its production
writer prompt and access to the supplied scene only. A derived immutable profile
changes the transport deadline to 120 seconds; generation settings are preserved.
Admission still uses the native snapshot builder, including its unused reviewer
snapshots. This is local preparation overhead, not reviewer generation.

`preview_execution` owns the two-step orchestration (writing, recording). Native
model journals exclusively own counting, receipts, unknown outcomes and turn
recovery. Native short-audio synthesis exclusively owns the generated WAV and its
processing receipts. Preview audio is not an accepted episode and never bypasses
production's publication gates. Only a complete script and complete audio result
can finish an audition. The native ten-turn ceiling fails explicitly rather than
truncating unfinished speech. Frozen preview versions select their original
execution path; old requests are never silently upgraded or rerun.

The writing timeout profile is reused by its content and version identity; its
producer identity is independent of individual auditions. Context membership
remains separate. Concurrent admissions converge or return the native busy
conflict before generation. Completed writing survives an interrupted synthesis;
an uncertain synthesis submission is never automatically repeated.

The interface displays writing and recording separately. One unfinished show is
autosaved on the current device per project/operator, retaining its context UUID,
complete editable values and audition history. New show resumes that draft; Home
provides Continue setup. Saving the show transfers the same UUID and clears the
local draft. Browser-storage failure is explicit and disables preview admission
until the draft can be retained. Saved shows remain server-owned. Clearing browser
data loses the local unsaved draft; paid/native receipts remain retained on the
server. This local installation does not provide cross-device draft sync.
