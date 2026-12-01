# Show casting and auditions — 2026-12-02

## Delivered behavior

Names, stable host identities, editable manner suggestions (four), editable pair
relationships (three), mutually exclusive storyteller/listener roles, and Gemini
voice selection are persisted in immutable show revisions. New episode preparation
and auditions share one compiler. Old show configurations and archived episode
serialization retain their previous shape and meaning. Display names are projected
into script/transcript views without rewriting canonical speaker identities.

New editable defaults use neutral descriptions, without names or episode-specific
role assignments embedded in prose. Changing a role swaps the other host's role;
the listening host's knowledge boundary remains a native contract. Newly selected
voices inherit a planning rate explicitly marked as an estimate, not calibration.

The 32-voice catalog combines the authenticated locale catalog (two ru-RU voices
on this installation) and the official 30 multilingual studio voices. Gemini
prebuilt voices expose no free `sample_audio`: first listening is a separately
confirmed native short synthesis. Browsing and quote preparation do not generate.
Catalog queries are bounded, page through the official ListVoices endpoint, and
reauthorize before each provider request and before publishing a response.

Conversation auditions use one labelled fictional story, native editorial
admission, frozen planning/recording/review instructions, the ordinary two-agent
recording, independent readings, and native synthesis/assembly. No second text or
audio generation engine was added. The existing fenced worker owns both queues.
Exact confirmation hashes bind requests and budgets. Saved results survive reload;
current/other settings can be compared and reapplied. History uses keyset pages;
voice samples do not crowd out conversation comparisons.

## Verification

Qualified in an isolated checkout based on b9aed215, with `evals/reports/` removed.
Concurrent unrelated changes to recording prompts/runtime were excluded. The
initial complete selection passed 54 backend tests; two added default/concurrency
regressions bring the qualified selection to 56 distinct backend cases (the final
casting module's 12 cases were rerun after those changes). Thirteen frontend
interaction tests, TypeScript production build, Ruff and whitespace checks pass.

Backend coverage includes show revisions, legacy replay, exact pinned casts,
role swaps, names/voices reaching native configuration, suggestion customization,
provider-free admission, one native quote under concurrent preparation/retry,
concurrent queue admission, native recording/readings/audio, exact paid-result
reuse, unknown synthesis outcomes, explicit restart recovery, authorization
revocation, per-page catalog authorization, foreign identities, ranged audio, and
history pagination. Native preparation's existing fail-fast busy lock is retained;
a concurrent caller retries to obtain the same quote, without another lock owner.

Frontend coverage includes editable suggestions, automatic role swapping, cast
persistence, explicit price consent for both auditions, saved conversation recovery
across remounts, current/previous settings, and retry buttons that cannot submit
the enclosing show form. Dialogs are portaled outside forms; native cancellation
is controlled by React, including while a paid submission is pending.

Browser checks on the actual installation: catalog/search, named voice metadata,
provider-free voice/conversation quotes, cancellation before dispatch, and desktop
1365×900/mobile 390×844 layout. Mobile document width remains 390, without horizontal
overflow. Search Enter does not submit the show. Console has no errors. The live
interface is served from the qualified source tree at http://127.0.0.1:8100/;
previews require explicit confirmation, while full episode paid actions remain off.
The installation was migrated to 0041; existing episodes remain available.

## Complete-operation measurements

Real PostgreSQL and filesystem objects; injected counting, generation and synthesis
transports; actual native journals, verification and ffmpeg processing. Raw runner
and measurements are in ignored `tmp/show-casting/`. No live paid inference.

| Operation | SQL calls | Object reads / bytes | Publications / bytes | Offline provider calls | Time | Peak Python allocation |
|---|---:|---:|---:|---:|---:|---:|
| First conversation preparation | 255 | 7 / 15,779 | 3 / 12,119 | 0 | 0.959s | 3.39 MiB |
| Exact preparation reuse | 2 | 0 / 0 | 0 / 0 | 0 | 0.015s | 0.14 MiB |
| Native conversation through assembled audio | 1,822 | 80 / 2,421,092 | 46 / 1,830,010 | 15 | 11.582s | 78.31 MiB |
| Completed result reuse | 2 | 0 / 0 | 0 / 0 | 0 | 0.002s | 0.05 MiB |

The first executor replay baseline unnecessarily walked native journals: 193 SQL
calls and six object reads (5,490 bytes). The completed-result boundary now returns
its already authorized result directly: two SQL calls, zero object/provider work.
Immutable native journals still own recovery of incomplete work. The 15 offline
provider calls comprise counting and generation for seven model turns plus one
synthesis; they are not real network charges. Peak Python allocation includes
first-load fixture/schema-validation overhead and excludes ffmpeg child RSS.
External provider request/response bytes remain unmeasured because paid transports
were not invoked. Durations are local observations, not provider latency predictions. Work is bounded
by one short sample, frozen run limits and paginated owner history; no cache grows
with prior auditions.

## Limits and unverified behavior

- No live paid synthesis/conversation was run. End-to-end external voice quality,
  latency and delivery remain unqualified; the authenticated catalog was checked.
- Only Gemini has a connected discovery catalog. Other provisioned synthesis
  profiles keep their configured voices and report unavailable discovery honestly.
- Duration is a planning target. Selecting a new voice does not calibrate it.
- Prices are native usage estimates/reservations from pinned configured rates,
  not a provider invoice. No customer billing service is implied.
- Uncertain paid outcomes and failed editorial runs are not blindly resubmitted.
  Failed jobs retain their journals for operator recovery; incomplete work is never
  exposed as a finished recording.
- Broader style/editorial policy, pronunciation, approval checkpoints, publication,
  account/billing and other previously deferred features remain outside this change.
