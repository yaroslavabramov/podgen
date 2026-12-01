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
