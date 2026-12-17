# Current execution state

[Writing steps](execution-journal.md) are stored directly. PostgreSQL updates
a role or turn alongside its evidence and cost. Completed roles keep their
result reference when later tool activity arrives. A failed transaction
cannot expose partial progress.

Readers check the run, input sets and contributing private records for the
requested stage or turn. The archive supplies input set IDs and withdrawal
evidence. Checks use the metadata transaction and expire before remote I/O.
The amount of work depends on how much history belongs to the selected attempt.

## Execution input ownership

| Stored fact | Owner and readers | Lifetime, transaction and recovery |
| --- | --- | --- |
| Episode configuration, progress and control | Production journal, runner and review | Immutable configuration per run. Update the head and append its event together under a row lock and revision check. The runner lease and epoch fence competing work. Resume from the committed head. |
| Admission, research documents and extracted content | Task inputs, acquisition and artifact writers, research and source readers | Keep exact manifest revisions, bytes and typed references. Stage bytes before publication. Lock the project for a manifest advance or artifact batch. Recover from the acquisition checkpoint and its verified body. |
| Search passages, vectors and run membership | Source index builder and source tools | Rebuild by content and configuration. Preserve run labels separately. Hold project and membership share locks for a local write batch and its cursor. Reauthorize after inference. Withdrawal closes the index. |
| Execution roots and derived requirements | Input binder, journal readers, model dispatch and checkpoint publication | Each immutable generation stores only the typed roots it introduces. Its identity covers the sorted union up to that generation. Admission, resume and repair verify this prefix. Rebuild a flat expansion only from the exact roots and authorized ancestors. Replace its resources and metadata together under the archive write fence. |
| Provider counts, requests, responses and costs | Model gateway, research and audio services | Retain exact requests and receipts. Writing stores current amounts per operation. Reconcile uncertain submissions before repeating paid work. |
| Accepted script, audio and playback | Editorial acceptance, render and export writers, playback readers | Preserve the accepted revision and proof, segment attempts and verified master. Rebuild derived playback data from authorized bytes. Recheck membership, artifact and byte access before serving data. |
| Access decisions | Membership, catalog, privacy and dependency ledgers, every reader and publisher | Fresh per metadata snapshot. Archive writes lock the project and membership, retrying only rolled-back SQL. Discard grants on relevant mutation, rollback, snapshot exit or remote I/O. |

Project version ordering serves quality review and write conflicts. Artifact batches
advance it by the number of new revisions. Task input and editorial head advances,
acceptances, quality invalidations and new catalog publications also advance it
without changing an existing dependency list. The project write fence alone leaves
the value unchanged.

A dependency revalidation can change a subject's active inputs and permanent
privacy ancestry. Revoking its acceptance can remove active inputs while retaining
privacy ancestry. Follow both kinds of edge through earlier generations and
catalog owners. Revalidation never grants access to a withdrawn ancestor.
Access invalidations and catalog revocations also advance the project version,
but denial follows the live resource identity. Membership, protected hashes,
runtime withdrawals and private entry denials can change without a version bump.
Every fresh read, action and publication must apply the relevant live conditions.

Migration 0044 indexes the latest dependency change per owning project and
subject revision. The two ledgers insert under the project fence and then advance
the version once. The projection records that next version in the same transaction.
A missing bump leaves a future marker and blocks use. Older revocations have no
version of their own, so migration marks previously revalidated subjects at
their current owner version. Downgrade discards the projection and preserves
the original expansion versions for the conservative reader.

Compare each expansion with newer changes to its own artifact identities,
including foreign, inherited and privacy-only rows. A missing or invalid owner
map requires reconstruction. Collect stale identities before granting any page,
leave the failed snapshot and recheck them under the project fence in batches
of 64. Within one batch, successive generations of one run may share a graph
only for the same purpose and after verifying that every prior root is still
present. Refresh ancestors before dependants, then retry the original operation.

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
Writing keeps the reservation when the provider returns incomplete pricing.
A definitive rejection releases the reservation.

A research head rebuilt on first use becomes visible in a fresh snapshot before
the next action. Polling a job or using the links in a response requires current
generation access even when an evaluator can inspect the archive. The initial
report or specific follow-up receipt is checked again for each outgoing contents
batch. An in-flight response is recorded with its charge before checking whether
the source and the new receipt can still be used. Withdrawal can therefore
stop later dispatches without erasing the evidence of an earlier paid call.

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

When a checkpoint publishes a role result, it can discharge an edge from that
checkpoint's live input decision. The same transaction must match the complete
local runtime or artifact reference under the evaluation purpose with both
read and privacy requirements. Unmatched references, blobs, large batches and
replays go through the general reader. Adding provenance to an existing runtime
invalidates the owner stamp of every expansion containing it. The next access
rebuilds affected sets from their immutable prefixes.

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
