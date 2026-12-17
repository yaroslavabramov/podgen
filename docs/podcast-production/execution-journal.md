# Writing steps and provider calls

Procrastinate delivers the episode job. The episode runner calls research, writing
and recording functions in order. A writing role can request tools and make several
model calls before it produces one result. These calls run in the same worker.
There is no task per model call.

## Writing journal ownership

| Stored data | Owner | How it is used |
| --- | --- | --- |
| Run, pinned inputs and overall status | `evaluation_writing_runs` | Resume the episode with the same configuration. |
| Role attempt | `execution_attempt_states` | Read the stage directly by run, stage and attempt index. A completed attempt points to its result. |
| Individual model turn | `execution_step_states` | Continue the tool conversation from the current request and response. |
| Provider usage | `writing_usage` | Keep a single amount per operation. Sum the current amounts for the run. |
| Requests, responses, events and tool results | `execution_entries` and `execution_objects` | Keep exact bytes for export, count reuse, debugging, tool replay and recovery. |
| Editorial content | Runtime records and artifacts | Publish the role result and its source references with the completion update. |

The [SQLAlchemy store](../../backend/src/podgen/persistence/private_journal/store.py)
writes current state, usage and evidence in the same PostgreSQL transaction.
A rollback discards all of them. An event alone cannot change a role.
The archive has no copy of the step update. Restoring the database requires
the state tables as well as the evidence.

## External calls

1. Prepare the native request. Reuse a saved count only for matching bytes
   and provider configuration. A pending count can be saved with the next
   request. If permission changes, capture the received count separately
   when the caller can still read the material.
2. The model gateway reserves the maximum priced cost for the call. The
   transaction that records submission checks the current dollar exposure,
   episode, workspace, input grants, worker delivery and global switch.
   If any check fails the worker cannot send the request.
3. PostgreSQL enforces unique dispatch identities. Commit before network I/O.
   A lost acknowledgement leaves a visible unresolved submission. Resume
   can retrieve an identified response or use an explicit recovery action.
4. A priced response replaces the reservation for that operation. A definite
   rejection releases it. Missing price information keeps the prior exposure.
   A late response can settle an old operation while its replacement stays active.
5. Tool calls point to the provider response that produced them. The worker
   derives structured research requests directly from that response. Saved
   results can be used on restart without calling the tool again.

The worker checks access on each external action. Private reads use current
membership, input bindings and withdrawals. See [input ownership](current-execution-state.md),
[budget recovery](input-budget-recovery.md) and [technical recovery](technical-recovery.md).

## Deployment and export

Migration 0061 stops on pre-release writing history. Preserve such databases
and object stores offline. Migration 0069 keeps current attempts and turns,
copies the last amount per operation and removes the coordinator and its
replay trigger. Stop old writers and back up the database before upgrading.
Rollback requires restoring that backup with the previous application.
Reapply the [service grants](../../backend/deploy/privileges.sql).

The archive payload label `execution-journal/3` describes the export format.
Exports page events by revision and position up to a fixed revision. They
read private bodies only within an authorized operation.
