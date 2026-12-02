# Guided audio review — 2026-12-03

## Result and ownership

Replaced the technical findings list with the prototype's single-spot review:
real bounded playback, saved speaker/text context, exact word highlighting,
yes/no answers, navigation, progress, skipped spelling variants, and a reviewable
summary before the existing paid repair confirmation. Feature code is separated
into a review controller, passage projection, spot card and playback contracts.
The full player remains the only owner of the audio element. No audio generation,
script/prompt editing, or change to production/recovery was used for validation.

Provisional answers are browser UI progress, scoped to actor/project/episode with
one retained master SHA in the value. They survive reload on that browser, never
cross devices, and are ignored for a different master. Corrupt/unavailable browser
storage does not prevent review. Confirmed repairs/acceptance remain canonical
server commands with their existing authorization, revision and idempotency checks.
Old findings cannot seek or repair replacement masters. Accepted audio is read-only.

The public findings projection adds compact exact character spans from existing
retained source selectors. No inferred timestamp, speaker guess, new artifact read,
source mutation, or model-facing contract change is involved. UTF-16 conversion is
explicit; the display excerpt never changes the complete persisted text.

## Verification

- Frontend: 24 tests pass, production TypeScript/Vite build passes.
- New cases cover bounded playback/stop, removing preview bounds on full-player
  seek, sequential yes/no decisions and changed answers, skip without confirmation,
  restoring only the same account/master, ignoring keyboard shortcuts in inputs,
  and repeated words/Unicode offsets in untimed source speech.
- Updated app HTTP integration test submits only explicitly marked defect IDs
  after the existing paid-repair confirmation; obsolete master findings expose no
  preview or decision controls.
- Two native HTTP full-path backend tests pass (126.83 seconds). Offline provider
  transports exercise generation, reading, range playback, contextual repair,
  acceptance and download. Findings spans resolve to exact current script text.
- Ruff and whitespace checks pass.
- Browser: actual 41:36 episode, 55 user-confirmation findings and 61 skipped spelling
  variants. Verified real preview playback and automatic stop at 101.2 seconds,
  shared audio-element count = 1. Verified saved speaker/context, exact highlighted
  occurrence, next/previous navigation, and responsive layouts at 1440×1000 and
  390×844. Mobile document width = viewport width = 390, card width = 316.
- Paid production or repair was not triggered in the live installation. Live
  judgments were not marked on the user's behalf.

## Operation measurements

Measured the complete `content.findings` projection, including its authorization
and retained verification/report dependency reads, against the actual episode's
116 candidates. The common prior episode journal lookup and HTTP transport are
outside these measurements. Raw results: `tmp/audio-review/measurements.json`.

| Measure | Before | After |
| --- | ---: | ---: |
| SQL statements | 58 | 58 |
| Object-store reads / bytes | 0 / 0 | 0 / 0 |
| Provider calls | 0 | 0 |
| JSON response bytes, UTF-8 | 22,132 | 34,402 |
| Elapsed seconds, single sample | 1.135 | 0.955 |
| Traced Python peak bytes | 20,494,040 | 24,853,203 |

Single-sample timing/memory is diagnostic, not a speed improvement claim. Source
span projection is linear in selected tokens and emits one range per touched
utterance. It adds no reads or calls as episode history grows. Browser decisions
and passage navigation add zero HTTP/provider requests; preview uses existing
HTTP Range audio playback and never downloads/allocates the full WAV in application
code. Database wire bytes, browser peak memory, concurrent multi-device progress,
and large-history performance were not measured. Existing 58-query report loading
was not redesigned by this UI change.

## Remaining capability boundaries

Recognition ranges remain hypotheses. Very broad or ambiguous ranges cannot be
made acoustically exact by this view. An absent saved selector falls back to
retained timestamps or expected words, without inventing context.
After repair the existing backend supplies corrected passages/check results and
prevents old findings being applied to the replacement. A new automatic full-master
check, arbitrary transcript edits, and prototype before/after editing workflows
remain outside this change. No paid live repair was used to claim those workflows.

## Follow-up: inserted speech context

The insertion case had no selected script tokens, so it lost context and rendered
“Extra speech” while the actual recognized word was relegated to a small label.
The findings view now projects a zero-width boundary from the saved expected-token
range: before its next token, or after the last token at EOF. The card shows the
recognized insertion prominently in that boundary, with surrounding original text.
No script or audio artifact is changed. Missing source alignment shows the actual
recognized words by themselves instead of inventing context. The question becomes
“Should these words be here?”; existing repair decisions keep their behavior.

Verified on actual spot 14 at 10:02: “и” is highlighted between “низкой,” and
“противной”. 26 frontend tests and one backend boundary regression pass; build and
Ruff pass. Existing full-path assertions now allow zero-width spans for insertions;
the heavy full-path suite was not rerun for this pure presentation projection.

Repeated projection measurement on the same 116-candidate episode: 60 SQL calls
before/after, zero object reads and provider calls, 34,402 → 35,038 UTF-8 JSON bytes.
Single samples: 1.290 → 1.162 seconds, traced peaks 20,492,891 → 24,853,340 bytes;
not a speed claim. Raw follow-up: `tmp/audio-review/insertion-measurements.json`.

## Follow-up: visible repair queue

A submitted repair left the old completed-check summary on screen with disabled
buttons. The actual command was durably queued behind a different episode in the
serial consumer; it had neither failed nor started. Pending repairs now replace
that summary with distinct queued/running cards. Episode badges use the same
command state, and a pending repair no longer appears as needing a user decision.
No scheduling, provider execution, polling interval, or authorization changed.

27 frontend tests and production build pass, including a regression for queued
→ running with no old repair-summary controls. Verified the real queued command
in the browser. Frontend assets were installed into the currently served release
without restarting or changing its active generation. This change adds zero HTTP,
SQL or provider calls; it projects the existing five-second episode read.
