# Current execution state

An episode has one production row. The runner advances its revision and records
the milestone in the same transaction. A web command row owns the job status
(`queued`, `running`, `interrupted`, finished); Procrastinate only delivers it.
A research poll can yield the worker while the provider prepares a result.

## Hosted workspaces

The API authorizes each customer action. Owners and editors can start work;
viewers can read. A delivery belongs to its workspace. The worker uses that
project for the entire delivery. The local CLI uses the actor's project
membership.

Revoking the initiating grant interrupts queued and running work. Before a
paid call the worker checks that its command is still running under the same
delivery. New spending also requires the global switch and the episode budget.

## Access

[Project access](../../backend/src/podgen/persistence/project_access.py) has
four roles: owner, editor, viewer and operator. Reading a record checks the
caller's role in its project. Private records (provider requests, responses
and reference scripts) are readable by owners and operators only. A catalog
artifact is readable from another project while its publication is active.
Each referenced record is checked when it is read; a read does not walk the
records it references.

## Writing and recovery

The [step store](execution-journal.md) saves a role or turn together with its
evidence, result reference and reported cost. Resume reads the saved state and
retries refused or unacknowledged requests within the technical recovery
limit. Writing estimates input size locally and uses provider usage to settle
the dollar budget.

## Run inputs

The worker resolves each new source in the requesting workspace and records
the source and everything it depends on in `writing_inputs`, once per run.
One recursive query over the reference tables
([dependencies](../../backend/src/podgen/persistence/dependencies.py))
collects those dependencies and also defines the documents a run may search.
Each writing step stores the last input ID it used; a composite foreign key ties
it to the same project and run. A step's checkpoint must reference only admitted
inputs or the run's own records. A text read checks that the file belongs to
the record it is read through.

Private provider bytes live in PostgreSQL. Each row of `writing_records` names
the files referenced by that record.

Use migration `0078_no_withdrawals` and reapply [service privileges](../../backend/deploy/privileges.sql)
with workers stopped.
