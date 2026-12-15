# Current execution state

The private journal owns both immutable facts and disposable current-state projections.
One checkpoint transaction publishes its fact, attempt state and physical-step state.
Readers obtain descriptors directly; they never replay payload history to answer a
current-state question. Archive and explicit audit readers retain the complete facts.

Invariants: projections reproduce revision-ordered folding, including terminal
semantic completion and physical failure propagation. Legacy descriptors seed the
projection when their first private fact arrives. Migration rebuilds from retained
facts without changing requests, receipts or accounting. Rollback exposes neither
facts nor their projected state; replayed commits do not apply a change twice.

Projections confer no access. Every read authorizes the run, the distinct input
sets and all contributing entries, including historical withdrawals and revoked
owned bytes. Authorization is local to the metadata transaction and never spans
provider or remote object I/O. Projection storage grows with attempts and physical
steps, rather than observations. Historical access checks remain indexed SQL work;
they must be measured rather than described as constant-time. Distinct input
bindings are projected by attempt/step/input identity. Live withdrawal queries
join the revocation indexes to retained facts; ordinary authorization does not
load and deduplicate the entire fact history.

Qualification requires a complete offline episode before/after comparison, query
and storage attribution, exact native requests and outputs, completed resume,
rollback/concurrent checkpoint tests and growth/withdrawal cases. Any unqualified
phase remains explicitly open in the evaluation report.

## Execution input ownership

A stage owns its already admitted immutable manifest and passes it through the
model/tool execution pipeline explicitly. A manifest value is not an authorization
grant. Public journal reads retain their own fresh checks; dispatch and publication
retain their existing authorization boundaries. There is no run-wide permission cache.

A source corpus used inside an execution receives that execution's prepared-input
owner explicitly. Locator validation, review handoff and factual evidence use the
same owner as source tools. Standalone inspection continues to use its public
material authorizer. Local compound reads share one bounded metadata operation;
provider calls and index inference remain outside metadata snapshots.

An action authorization proves the read authorization for each matching purpose
in that exact snapshot: the action SQL checks the union of purpose-bound resources.
Its derived read fact is discarded by the existing I/O, transaction and publication
invalidation rules. Read authorization never proves permission for an action.

Prepared-input authorization accepts a bounded union of input generations. Every
expansion must be fresh and owned by its exact run. Resources are deduplicated by
owner, kind, identity, complete binding, read requirement and checking purpose
before live conditions run. Different bindings or purposes never collapse. The
same owner serves checkpoint parents and archive/current/history read batches;
no new state machine or authorization lifetime is introduced.

Stage descriptor reads accept up to 64 requested stages in one operation. Token
and cost recovery share the same immutable descriptor values; export consumes one
initial descriptor snapshot rather than reading every stage again. Authorization
of request/response bodies and evidence remains at their actual reading boundary.
Research selection scans compact event metadata and opens only selected report
receipts in bounded batches, retaining exact evidence hashes and selection order.
Accounting validates a complete charge batch before querying the latest facts;
revisions, evidence binding, totals and compare-and-swap conflicts are unchanged.

Private metadata reads load their live membership, run identity, exact input owner
and entry/owned-byte denial facts with the requested descriptor. The non-deferrable
execution-entry foreign keys prove run/input ownership in that same snapshot.
These facts feed the existing authorization owner; they do not create a separate
permission mechanism. Run inspection still requires the original actor, while a
project evaluator may read another actor's private archive. Missing-run inspection
still authorizes membership before returning absence. No grant survives I/O.

### Reading a result with several generations of inputs

A runtime read or publication collects the input generations of its required runtime
references before validating them. The common metadata reader handles this for
writing, audio and export. It follows required runtime edges, checks the distinct
sets together in batches of 64, and keeps successful traversal state inside the
existing transaction. Type, audience, artifact and byte checks still belong to
their respective readers. An unrelated prefetched node cannot deny a read.
Publication invalidation and a new transaction discard the traversal state.

PostgreSQL verifies an input resource's binding to an immutable artifact, runtime
record, blob or catalog publication when the expansion is written. Statement triggers
project only missing or mismatched identities from each changed batch. Deletes and
updates remove obsolete exceptions in the same transaction. Migration backfills
the projection for existing rows. Readers recheck exceptions against the actual
target, including a target created since the write.

On each fresh boundary the database checks expansion versions, current roles,
access withdrawals, entry and owned-byte denials, catalog revocations and protected
bytes for the requested purpose. The input index enumerates distinct owning
projects; negative facts are matched to qualifying resources. An evaluator reading
as an evaluator needs no per-blob private classification lookup for an owner where
they hold the requisite role. A generation action must enforce the generation
constraints even for a project owner. No SQL transaction spans provider I/O.
