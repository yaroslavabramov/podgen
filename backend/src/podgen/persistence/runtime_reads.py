"""Authorize complete runtime roots before fetching any requested payload."""

from podgen.domain.errors import ContractError

from .access_facts import access_facts
from .database import bounded_rows
from .execution.parents import authorize_parents
from .execution.reads import current_inputs
from .read_authorization import read_connection


def require_in_snapshot(repo, tx, project, references, *, existing_only=False):
    """One provenance and dependency policy for values, byte bindings and plain reads."""
    reader = access_facts(repo, tx)
    facts = reader.runtimes
    facts.require(repo, project, references, use_bindings=True, reader=reader)
    if existing_only:
        # Absence comes from the metadata query. A present row with the wrong
        # kind or an inaccessible dependency must fail the entire read.
        references = [ref for ref in references if (project, ref.record_id) not in facts.missing]
    authorize_parents(
        repo,
        tx,
        project,
        [
            ref.record_id
            for ref in references
            if facts.rows.get((project, ref.record_id), {}).get("execution_input_set_id") is not None
        ],
    )
    for ref in references:
        repo._runtime(tx, project, ref)
    return references


# The repository has already materialized even one-shot iterators. A stale
# input refresh must authorize exactly the same roots on every attempt.
@current_inputs
def authorize_many(repo, project, references):
    if not references:
        return
    with read_connection(repo) as tx:
        require_in_snapshot(repo, tx, project, references)


@current_inputs
def read_many(repo, project, references, *, existing_only=False, evaluation=False):
    if not existing_only and len(references) > 64:
        raise ContractError("runtime_read_batch_too_large")
    if not references and not existing_only and not evaluation:
        return {}
    with read_connection(repo) as tx:
        if not references:
            repo.authorize_project(tx, project)
        selected = {}
        for offset in range(0, len(references), 64):
            batch = references[offset : offset + 64]
            checked = require_in_snapshot(repo, tx, project, batch, existing_only=existing_only)
            selected.update((ref.record_id, ref) for ref in checked)
        if evaluation:
            # Use the role already returned with the root metadata in this snapshot.
            from .project_access import require_evaluation

            require_evaluation(repo, tx, project)
        # Authorize the whole batch first, including committed local outputs.
        values = {}
        if graph := repo._runtime_graph.get():
            for ref in selected.values():
                if (payload := graph.payload(project, ref)) is not None:
                    values[ref] = payload
        for row in bounded_rows(
            tx,
            "SELECT record_id,payload FROM runtime_records WHERE project_id=:p AND record_id=ANY(:ids)",
            [identity for identity, ref in selected.items() if ref not in values],
            p=project,
        ):
            values[selected[row["record_id"]]] = row["payload"]
        return {ref: values[ref] for ref in selected.values()}
