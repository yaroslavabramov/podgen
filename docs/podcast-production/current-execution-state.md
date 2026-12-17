# Current execution state

An episode has one production row. The runner advances its revision and records
the milestone in the same transaction. Procrastinate owns delivery. A research
poll can yield the worker while the provider prepares a result.

## Hosted workspaces

The API authorizes each customer action. Owners and editors can start work.
A delivery belongs to the immutable workspace and its executor. The worker
uses that project for the entire delivery, including generation and private
record readers. The executor cannot act as a catalog operator. The local CLI
uses the actor's current project membership.

Revoking the initiating grant interrupts queued and running work. Before an
external action the worker checks that it still owns the delivery. New spending
also requires the global switch and the episode budget.

## Writing and recovery

The [step store](execution-journal.md) saves a role or turn together with its
evidence, result reference and reported cost. Resume reads the saved state.
An unfinished external submission stays visible so a restart can retrieve a known
response before starting another request. Writing estimates input size locally
and uses provider usage to settle the dollar budget.

## Execution input ownership

Writing and search use the same source reader. It loads metadata in batches,
checks each referenced input, and returns only the resources actually used.
A withdrawn input blocks reads through any of its consumers.

The worker resolves each new source in the requesting workspace and stores
its references in `writing_inputs`. Each resource appears once per run.
PostgreSQL serializes additions under the project write lock. Retrying the
same admission leaves the saved rows unchanged.

The editor loads materials at start or resume. A successful research request
adds only the new sources. Search pages belong to the writing manifest.
Research can prepare vectors against a shared packet before writing resumes.

Each writing step stores the last input ID it used. A composite foreign key
ties that ID to the same project and run. A step includes only inputs up to
that ID. Withdrawing a later source leaves earlier steps readable.
The [withdrawal query](../../backend/src/podgen/persistence/execution/live_query.py)
checks the requested range. The existing `artifact_blobs` and `runtime_blob_refs`
tables identify the files belonging to each document.

Private provider bytes live in PostgreSQL. Each row of `writing_records` names
the files referenced by that record. The same bytes can also exist as an
independently uploaded project document. Withdrawing a document affects steps
that used it, leaving unrelated replies and earlier inputs available.
The worker checks withdrawals before starting model and tool calls and
publishing results. A reply already in flight can be stored after a source
withdrawal. Reading it still requires access to the sources used by its step.

Use migration `0076_search_documents` and reapply [service privileges](../../backend/deploy/privileges.sql)
with workers stopped. The API can read bindings. Only the worker can add them.
