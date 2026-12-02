# Show audition history isolation

The creation form previously loaded all actor-owned auditions and filtered only by
production preset. Another draft's saved settings therefore appeared in a new show.

The editor now scopes reads and preparation by its preallocated show UUID. The same
UUID is used on save and subsequent settings visits. Durable membership is separate
from reusable content fingerprints, native journals and provider receipts. Existing
unbound history is retained but never assigned to a show by guessing from settings.
Authorization is fresh on attachment after preparation and on every public read.
Migration 0043 adds the membership table and ordered history index.

Qualified isolated checkout (concurrent recording edits excluded, reports absent):
14 backend casting/context tests passed; final membership query and concurrent
attachment rechecked with 2 context tests. Frontend: 16 tests and production build.
Regressions cover empty fresh drafts, successive drafts, saved-show navigation and retaining draft history on save,
repeated exact preparation in two contexts, idempotent concurrent attachment,
scoped pagination and rejection of another actor's audition. No paid generation
was started for qualification.

Complete HTTP history read measured with real PostgreSQL, 100 and 1,000 auditions
in a fixture project, one linked to the selected context. Both baseline global and
scoped reads use 2 SQL calls including fresh authorization; no provider requests or
object reads/writes. Baseline returns 20 unrelated items / 6,564 response bytes.
Scoped: 1 item / 355 bytes; a fresh draft: 0 items / 31 bytes. At 1,000 records,
Python peaks were 109,107 / 77,177 / 75,926 bytes respectively. First-request
initialization raises the 100-record baseline peak to 361,017 bytes.

EXPLAIN ANALYZE verifies the context history index and a single primary-key lookup
for its one audition: 7 shared buffer hits at 1,000 records, 0.021 ms SQL execution
on this machine. A bounded lateral lookup prevents the planner from scanning all
actor history to join a small context. Response construction is bounded to 21 rows
per page. Raw measurements and plans are in tmp/audition-contexts/. Larger histories
and live-provider latency were not measured; preparation/generation content identity
and replay behavior are unchanged.
