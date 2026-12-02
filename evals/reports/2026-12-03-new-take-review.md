# Review of new takes — 2026-12-03

## Behavior and ownership

After local repair, the prototype's guided card now switches to **Check the new
takes**. Each replacement has real bounded playback, source text, speaker,
**New take** marker, yes/no decisions, progress/navigation and the existing repair
confirmation for rejected takes. Automatic recognition results do not count as a
human review. The previous static corrected-passage list is removed.

The public findings adapter resolves the exact retained local master through the
existing audio-subject resolver. It projects inserted frame ranges, context radius,
script spans, native master record ID and audio SHA. It adds no WAV read, audio
extraction, source modification or provider call. The frontend refuses those ranges
on mismatched media. The master record identifies a fresh review round even when
a deterministic provider returns identical audio bytes. Provisional decisions
remain browser state; canonical repair and acceptance remain authorized commands.

`repair_targets.py` owns bound current replacement groups and retry configuration.
When a human rejects a new take, only IDs in that current master's saved proposals
are eligible. Native V2 preparation selects the exact replacement timeline group
using its midpoint; it does not apply earlier recognition timestamps to new audio.
The versioned retry proposal ID includes current master record and original
candidate. Existing leases, immutable configurations/approvals, provider receipts,
expected revisions and command idempotency retain ownership of paid execution.
No original prompt or saved first-round proposal changes.

## Checks

- Frontend: 30 tests pass; production build passes. New cases cover post-repair
  review rather than old findings, exact new-master playback bounds, rejecting an
  automatically checked take, selection of only rejected IDs, media SHA mismatch,
  and a fresh review for a different native master with identical audio bytes.
- Two native full-path HTTP tests pass (160.14 seconds). Verification covers two successive contextual repairs,
  explicit approval, exactly one synthesis per round, idempotent submission replay,
  rejection of duplicate execution at a stale revision, current-master playback
  ranges, acceptance and downloads. Provider transports are offline fixtures.
- Ruff and whitespace checks pass.
- Browser verification on the actual repaired 41:37 episode: three new takes
  appear with current times 15:13, 23:33 and 26:51. Real first-take playback starts
  at 909.495 seconds with context, stops at 922.185229 seconds, and uses one audio
  element. Next/previous changes the displayed take and resets its clip position.
  No listener verdicts were marked on the user's behalf.
- No paid live regeneration was initiated for UI validation.

## Measurements and limits

Representative retained operation: actual 41:36 episode, 116 original findings,
three replacements. Complete findings projection (prior common episode lookup and
HTTP transport excluded): 60 → 78 SQL statements, zero object reads/bytes and zero
provider calls. JSON UTF-8 size 38,184 → 38,982 bytes. Single-sample time
0.954 → 1.088 seconds; traced Python peaks 22,809,238 → 24,873,523 bytes. Canonical
subject resolution initially cost 100 SQL statements; a bounded native read
operation removed repeated authorization/dependency walks, reducing that to 78.
Fresh authorization remains at every new public read. Raw measurements:
`tmp/audio-review/new-takes-measurements.json`.

The added resolution occurs once for the current master, not once per replacement;
projection is linear in that master's edits. Large-history authorization walks and
browser peak memory were not benchmarked. Paid production-scale retry latency and
peak PCM memory were not measured; native synthesis/localization/splicing remains
the same operation as first-round repair. There is no new automatic full-master
recognition pass or arbitrary transcript editing. Confirmation still controls
paid re-recording; merely opening or playing the new-take card is free.
