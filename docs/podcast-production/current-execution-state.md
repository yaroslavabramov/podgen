# Current execution state

An episode has one production row. The runner advances its revision and records
the milestone in the same transaction. Procrastinate owns delivery. A research
poll can yield the worker while the provider prepares a result.

## Writing and recovery

The [step store](execution-journal.md) saves a role or turn together with its
evidence, result reference and reported cost. Resume reads the saved state.
An unfinished external submission stays visible so a restart can retrieve a known
response before starting another request. Writing estimates input size locally
and uses provider usage to settle the dollar budget.

## Execution input ownership

The [binder](../../backend/src/podgen/persistence/execution/inputs.py) checks new
sources against the project and their intended use. It appends their typed
references to the run in the same transaction as the new input set. Adding the
same inputs again returns the existing set.

- `execution_input_sets` records each addition to a run. An earlier step keeps
  its original input set. Sources added later are visible to later steps only.
- `writing_bindings` stores each resolved source once per run, including which
  document owns each text blob. The first generation controls when a binding
  becomes visible. `execution_input_resources` is a SQL view of these bindings.
- A source withdrawn from the project or its catalog becomes unavailable to
  readers. [The withdrawal query](../../backend/src/podgen/persistence/execution/live_query.py)
  checks only the selected run and generations. Reading never writes access data.
- Artifact revisions store their immutable inputs. `revision_links` indexes local
  relationships. A different set of inputs requires a new revision.

Private provider bytes live in PostgreSQL. Each row of `writing_records` names
the files referenced by that record. The same bytes can also exist as an
independently uploaded project document. Withdrawing a document affects steps
that used it, leaving unrelated replies and earlier inputs available.
The worker checks withdrawals before starting model and tool calls and
publishing results. A reply already in flight can be stored after a source
withdrawal. Reading it still requires access to the sources used by its step.

Use migration `0073_published_outcome` and reapply [service privileges](../../backend/deploy/privileges.sql)
with workers stopped. The API can read bindings. Only the worker can add them.
