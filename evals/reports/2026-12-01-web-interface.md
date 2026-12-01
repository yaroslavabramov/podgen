# Web interface verification — 2026-12-01

The interface has been exercised against an isolated migrated PostgreSQL database.
The native integration case uses the real coordinator, persistence, source
acquisition, editorial cycle, assembly and recognition, with every external
transport replaced by a local fixture. It then reads the plan and its separate
review, script, sources and findings through HTTP; requests a WAV byte range;
submits and consumes acceptance; and downloads the final script and receipt.
Provider-call counts remain unchanged during HTTP review and acceptance.

Browser QA covered home, show library/settings, editing and persistence across a
reload, provider-free preparation, the production page, account availability and
actual playback of the persisted offline signal. Desktop (1280×720) and mobile
(390×844) were inspected against the prototype. Mobile overflow was corrected;
measured document width equals viewport width on composer, settings, episode and
listening pages. The visual reference's palette, typography, cards, spacing,
sidebar and form layout are reused. Unsupported actions have explicit explanations.
The synthetic signal verifies media mechanics, not spoken quality.

## Whole-operation measurements

A read-only TestClient probe measures the complete HTTP response, SQL calls,
object-store reads, response size and peak Python allocations. It never submits
provider work. Reproduce using `backend/benchmarks/web_interface/probe.py` with an
explicit installation config. Raw results are in `tmp/web-interface/` locally.

| Operation | Initial adapter | After request-scoped batching |
| --- | ---: | ---: |
| Plan + final script | 54 SQL; 0.887 s; 1.92 MB peak | 38 SQL; 0.689 s; 1.88 MB peak |
| 64 KiB audio range | 124 SQL; 0.986 s; 1.37 MB peak | 34 SQL; 0.211 s; 0.74 MB peak |
| Recognition findings | 88 SQL; 0.645 s; 0.88 MB peak | 35 SQL; 0.161 s; 0.39 MB peak |

These use one native offline episode. Related archive reads now share the existing
bounded `read_operation` context within one public request. There is no persistent
access cache and no new alternative archive implementation. New HTTP requests
check authorization afresh. Media responses stream the authorized immutable file
through byte ranges; the complete WAV is not loaded by the adapter.

A separate library probe compared 4 episode heads with 5,004 heads: 3 SQL statements
in both cases, zero object reads, response sizes 2,276/25,664 bytes (4/50 heads),
and Python peaks 248,244/252,146 bytes. Times were 0.053/0.062 seconds in single
samples. Additional rows were synthetic metadata in the isolated database.
This checks bounded head reads, not large-corpus editorial validation.

## Remaining verification limits

No real paid generation or repair was initiated for interface development. Actual
provider outages, a long live dialogue, real-provider repair, acoustic
quality, large source/history graphs, production migration/cutover, multi-user
hosting, and external authentication are not qualified by these checks. Existing
runtime repair tests remain relevant; the new native HTTP integration also submits
a confirmed finding, consumes its repair command with fixture synthesis and
recognition, verifies the inserted words, and rejects replay against a new master.
Replaying the same completed command ID creates no new work. Old finding times
are not used to seek the replacement master in the UI. The local object store is required; S3 HTTP streaming
is deliberately not advertised. Historical unverified assemblies support listening
but do not expose the verified-master repair/acceptance controls.

## Checks

Final checks: the complete backend suite passed 15 tests; after adding the
queued-pause regression, its final control suite passed 14 tests (16 distinct
backend cases including both native production cases). All 8 UI tests, the
TypeScript production build, targeted Ruff checks and `git diff --check` passed.
Migration 0037 was also applied from an empty isolated database and its final
indexes were checked.

The backend suite covers native solo production through HTTP with and without a
confirmed local repair, plus show revisions and stale writes, episode preparation
replay, input validation, project withdrawal, server-side pagination/search,
archive/restore, CSRF and host boundaries, command concurrency/replay, worker
fencing/restart, versioned range playback/downloads and bounded library SQL.
Frontend tests cover navigation, explicit paid confirmation, show saving,
provider-free preparation, an unsent brief across remounts, connection errors,
empty state, selecting a repair and hiding obsolete master timestamps.

The production TypeScript build and targeted Python Ruff checks pass. The backend
integration uses a migrated isolated database and fixture transports, not paid
accounts. There are no test dependencies on retained reports or ignored tmp data.
One existing Alembic configuration deprecation warning remains.

## Correction after real-episode review

The initial browser review used offline fixtures and missed failures on the real
archive. It did not establish that the interface matched the prototype or worked
with all retained production formats. The user's screenshots exposed raw retry
states, provider redirect URLs, unreadable scripts and reviewer internals.

The corrected views were checked against all six actual production heads.
All plan/script/source/history endpoints returned 200. Penicillin has 71 checked
passages, light 70, cable 57 draft passages, and the older completed hieroglyphs
recording 32 checked passages. The two unfinished hieroglyphs attempts have no
saved script; the UI states that explicitly. No run was resumed or accepted.
No paid provider was called.

The penicillin failure was a retained-input expansion refresh incorrectly requiring
new generation access to evaluator-only bytes. Constraint derivation is now
separate from generation admission. Regression cases prove retained evaluation
reads work, generation binding/action still fail, and removing membership closes
reads. No privacy classification or archived model request was changed.

The plan endpoint now projects a short story outline rather than returning the
reviewer's strengths, findings, duration notes or internal act instructions. The
complete plan/review remain in the existing archive. Source rows use acquired
titles/resolved origins and distinguish saved material from links; they make no
claim of full reading or on-air citation. Explicit web jobs and the coordinator
lease determine activity. Old stopped attempts no longer animate or enter Needs
You. History keeps milestones and recording updates instead of retry noise.

The eight-stage pipeline reuses the prototype's Podgen/You grouping. Player
layout, SVG controls and waveform use the reference styles. The waveform is real
PCM RMS, persisted by content and algorithm identity; no decorative signal was
invented. Saved current-master sentence mappings enable transcript seeking.
Pausing a pending `play()` no longer produces a false playback error.

Browser inspection covered real light playback and penicillin playback, transcript
seeking (26.934875 s), the actual plan, sources and history at desktop width 1440
and mobile width 390. Mobile document/body width both measured 390. The final
player remains usable at the normal in-app browser size. No acceptance or repair
was submitted against production data during QA.

### Complete operations on real audio

Raw outputs: `tmp/web-live/corrected-probe.json`, `final-probe.json`,
`legacy-probe.json`, `all-episodes-check.json`. Run the committed probe with
`--episode <run-id> --media`; waveform derivation is the only optional media write.
Each request includes fresh authorization, SQL, archive resolution and HTTP output.

| Operation | Penicillin | Light |
| --- | ---: | ---: |
| Script | 34 SQL, 1.133 s, 52,933 response bytes | 28 SQL, 0.349 s, 49,093 bytes |
| Product plan | 19 SQL, 0.068 s, 3,464 bytes | 17 SQL, 0.078 s, 3,188 bytes |
| Source catalog | 12 SQL, 0.134 s, 15,623 bytes | 11 SQL, 0.093 s, 11,584 bytes |
| Warm waveform + transcript | 38 SQL, 0.380 s, 0 PCM bytes | 32 SQL, 0.292 s, 0 PCM bytes |

The earlier raw plan views returned 53,604/48,842 bytes. Penicillin script/audio
previously failed access entirely. First waveform construction read 249,605,268
and 232,847,850 PCM bytes in bounded chunks; whole-operation Python peaks were
5.80/4.99 MB. Warm operations read only the 0.78/0.70 MB saved timeline plus
metadata, not the full WAV. The older assembly also passed: 105,367,680 PCM bytes
on first derivation, zero on reuse; Python peaks 5.04/2.38 MB. Concurrent requests
are tested to derive one waveform, and a cached derivative cannot survive an
access withdrawal as a read grant. A new master uses a different content key.

The existing isolated 5,004-head catalog still returns 50 heads in 3 SQL calls,
0 object reads, 0.066 s and 0.30 MB Python peak (initial 4-head sample: 3 SQL,
0.053 s, 0.25 MB). Isolated history fixtures with 100 and 10,000 raw transitions
both returned two milestones/173 bytes, in 0.009/0.019 s. The SQL history projection
scans one episode's metadata; database CPU/work grows with that history, even
though HTTP output and Python allocations stay bounded. PostgreSQL peak memory,
million-event histories and multi-user hosting have not been qualified. Timings
are single diagnostic samples, not latency guarantees.

### Checks and remaining gaps

The final combined backend selection passed 48 tests (web controls, both native
HTTP production paths, input refresh, input ownership, batch boundaries, compact
plans and acceptance after a lost command receipt). This final run used an
isolated checkout of the qualified code: concurrent unfinished core changes and
migration 0039 were excluded. The UI suite passed 9 tests, including the
load/pause race. TypeScript production build, targeted Ruff
and diff checks passed. Migration 0038 was applied to the isolated and real local
databases. Tests do not require the ignored measurements or report directory.
One existing Alembic configuration deprecation warning remains.

Chapter navigation is still unavailable: saved scripts do not bind editorial acts
to recording times. Planned durations are not substituted for timestamps. On-air
claim/source links, arbitrary script edits, uploads and the other previously
listed unsupported controls remain in Account availability. Large-corpus provider
execution and acoustic quality are not qualified by this UI correction. The live
local server keeps paid actions disabled.

The interactive local server is launched from that isolated committed checkout,
with its own built frontend and the explicit real-data installation config. This
prevents concurrently edited, unqualified runtime modules from being loaded into
the user's open interface. Migration 0039 was not applied as part of this UI work.
