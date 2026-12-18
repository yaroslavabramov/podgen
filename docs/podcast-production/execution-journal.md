# Writing steps and provider calls

Procrastinate delivers the episode job. The episode runner calls research, writing
and recording functions in order. A writing role can request tools and make several
model calls before it produces one result. These calls run in the same worker.
There is no task per model call.

## Writing journal ownership

| Stored data | Owner | How it is used |
| --- | --- | --- |
| Run, pinned inputs and overall status | `evaluation_writing_runs` | Resume the episode with the same configuration. |
| Writing inputs | `writing_inputs` | Each step points to its last admitted input in the same run. |
| Role attempt | `execution_attempt_states` | Read the stage directly by run, stage and attempt index. A completed attempt points to its result. |
| Individual model turn | `execution_step_states` | Continue the tool conversation from the current request and response. |
| Provider usage | `writing_usage` | Keep a single amount per operation. Sum the current amounts for the run. |
| Requests, responses, events and tool results | `execution_entries`, `writing_records` and `execution_objects` | Keep exact bytes for export, debugging, tool replay and recovery. |
| Editorial content | Runtime records and artifacts | Publish the role result and its source references with the completion update. |

The [SQLAlchemy store](../../backend/src/podgen/persistence/private_journal/store.py)
writes current state, usage and evidence in the same PostgreSQL transaction.
A rollback discards all of them. An event alone cannot change a role.
The archive has no copy of the step update. Restoring the database requires
the state tables as well as the evidence.

## Role execution

Research, tool calls and dialogue recording use the same model turn executor.
Each turn stores its request and the ID of the provider response record. Tool
calls reference that record directly. The role stores aggregate usage and
points to the final turn’s original response, including its original metadata.
If the worker stops before publishing the role result, the next worker loads
the saved turns and resumes from the completed work. A late response can settle
usage without reopening a superseded attempt.

## External calls

1. Estimate the serialized request locally with tiktoken (o200k_base). This
   estimate guides conversation rotation and reserves input cost. It is not
   provider usage. Both adapters submit directly with an output limit.
2. The transaction that records submission checks the episode, project role,
   live delivery, spending switch and budget including the pending reservation.
   A request may cost more than estimated, particularly with provider-side tools.
   Actual usage determines the remaining budget for the next call.
3. PostgreSQL enforces unique dispatch identities. Commit before network I/O.
   A lost acknowledgement leaves a visible unresolved submission. Resume
   retrieves an identified response or retries within the technical limit.
4. A priced response replaces the reservation for that operation. A definite
   rejection releases it. Missing price information keeps the prior exposure.
   A late response can settle an old operation while its replacement stays active.
5. Tool calls point to the provider response that produced them. The worker
   derives structured research requests directly from that response. Saved
   results can be used on restart without calling the tool again.

The API authorizes workspace roles and interrupts pending and active jobs on
revocation. The worker checks that its command is still running. See
[run inputs](current-execution-state.md#run-inputs),
[budget recovery](input-budget-recovery.md) and [technical recovery](technical-recovery.md).

## Deployment and export

Migration 0061 stops on pre-release writing history. Preserve such databases
and object stores offline. Migration 0069 keeps current attempts and turns,
copies the last amount per operation and removes the coordinator and its
replay trigger. Migration 0070 interrupts jobs on workspace membership changes.
Migration 0072 gives each private record its own project-scoped primary key
and keeps request and response bodies separate from project storage.
The API reads published results. Only workers and restore operators can read
private writing records and provider bytes. Migration 0073 removes redundant
validation certificates for published scripts. Submission flags,
failure codes, response record IDs and required reservations are part of each new step descriptor.
Migration 0074 keeps one row per admitted resource and removes the input set
history. Migration 0077 replaces the evaluator role and audience with owner
access to a private archive. Migration 0078 removes source withdrawals.
Migration 0075 keeps existing document links and removes the acquisition
trigger, duplicate JSON references and redundant request hashes.
Start new runs after upgrading. Prior development runs lack this state.
Stop old writers and back up the database before upgrading.
Rollback requires restoring that backup with the previous application.
Reapply the [service grants](../../backend/deploy/privileges.sql).

The archive payload label `execution-journal/3` describes the export format.
Exports page events by revision and position up to a fixed revision. They
read private bodies only within an authorized operation.
