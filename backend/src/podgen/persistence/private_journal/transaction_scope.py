"""Read a checkpoint's authoritative head, parents, charge revisions and permissions once."""

from dataclasses import dataclass

from podgen.domain.errors import AccessDenied, ContractError
from podgen.persistence.database import query
from podgen.persistence.execution import live
from podgen.persistence.project_access import allows_evaluation

from . import accounting, bindings

_PARENT_FIELDS = (
    "entry_id",
    "input_set_id",
    "checkpoint_kind",
    "step_id",
    "attempt_id",
    "operation_id",
    "data",
    "owned_objects",
    "archive_views",
    "owned_hashes",
)
_PARENT_COLUMNS = ",".join(f"e.{name} AS parent_{name}" for name in _PARENT_FIELDS)
_EXTRA = {"member_role", "denied", "stale_sets", "allowed", "prior_charges", "sources"}


@dataclass(frozen=True)
class Basis:
    """Immutable inputs to a single CAS. No access decision survives upload."""

    head: dict | None
    parents: dict
    charges: dict
    sources: tuple

    @property
    def revision(self):
        return self.head["revision"] if self.head else 0

    def sets(self, command):
        requests = dict.fromkeys((p["input_set_id"] for p in self.parents.values()), False)
        requests[command.input_set_id] = command.action
        return tuple(requests.items())


def load(repo, tx, project, command):
    """A single snapshot defines both the next revision and the charges it may correct."""
    operations = accounting.operations(command)
    prior = accounting.PRIOR_CHARGES if operations else "NULL"
    columns = _PARENT_COLUMNS + "," if command.parents else ""
    parents = (
        """LEFT JOIN execution_entries e ON e.project_id=r.project_id AND e.run_id=r.run_id
           AND e.entry_id=ANY(CAST(:parents AS uuid[]))"""
        if command.parents
        else ""
    )
    parent_hashes = " || e.owned_hashes" if command.parents else ""
    requests = [(command.input_set_id, command.action)]
    decision, params = live.decision(repo, project, requests)
    refs = bindings.collect(command)
    # Resolve parent-owned references first. Joining their bindings here would
    # repeat the same result for every parent, even on purely private transitions.
    sources = "NULL" if command.parents else bindings.selection(refs, command, params)
    rows = (
        query(
            tx,
            f"""WITH access_check AS MATERIALIZED ({decision})
        SELECT {columns}m.role AS member_role,a.*,({prior}) AS prior_charges,{sources} AS sources,
        EXISTS(SELECT 1 FROM execution_entry_denials
          WHERE project_id=:p AND entry_id=ANY(CAST(:parents AS uuid[]))) OR
        EXISTS(SELECT 1 FROM blob_access_revocations
          WHERE project_id=:p AND sha256=ANY(CAST(:hashes AS text[]){parent_hashes})) AS denied,
        h.*
        FROM evaluation_writing_runs r
        JOIN execution_input_sets s ON s.project_id=r.project_id AND s.run_id=r.run_id AND s.set_id=:set_id
        LEFT JOIN execution_heads h ON h.project_id=r.project_id AND h.run_id=r.run_id
        JOIN project_members m ON m.project_id=r.project_id AND m.actor_id=:actor
        {parents}
        CROSS JOIN access_check a
        WHERE r.project_id=:p AND r.run_id=:r AND r.actor_id=:actor""",
            **params,
            r=command.run_id,
            set_id=command.input_set_id,
            parents=list(command.parents),
            operations=operations,
            hashes=sorted({obj.reference.sha256 for obj in command.objects.values()}),
        )
        .mappings()
        .all()
    )
    if not rows or any(row["denied"] for row in rows):
        raise AccessDenied()
    row = rows[0]
    if not allows_evaluation(repo.purpose, row["member_role"]):
        raise AccessDenied()
    live.verify_decision(repo, tx, project, requests, row)
    parent_rows = {}
    if command.parents:
        parent_rows = {
            item["parent_entry_id"]: {field: item["parent_" + field] for field in _PARENT_FIELDS}
            for item in rows
            if item["parent_entry_id"] is not None
        }
    if set(parent_rows) != set(command.parents):
        raise ContractError("private_control_owner_mismatch")
    head = None
    if row["revision"] is not None:
        head = {k: v for k, v in row.items() if not k.startswith("parent_") and k not in _EXTRA}
    external = tuple(bindings.external(refs, command, parent_rows))
    bindings.validate(tx, project, command, external, row["sources"])
    result = Basis(head, parent_rows, row["prior_charges"] or {}, external)
    # Only references to an older input generation can require a second decision.
    extra = [pair for pair in result.sets(command) if pair[0] != command.input_set_id]
    if extra:
        live.authorize_many(repo, tx, project, extra)
    return result
