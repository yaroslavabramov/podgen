"""Read a checkpoint's authoritative head, parents, charge revisions and permissions once."""

from dataclasses import dataclass

from podgen.domain.errors import AccessDenied, ContractError
from podgen.persistence.execution import live
from podgen.persistence.execution.live_query import authorization_for
from podgen.persistence.project_access import LOCK_MEMBER, allows_evaluation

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


@dataclass(frozen=True)
class Basis:
    """Locked inputs and previous state for one checkpoint transaction."""

    head: dict | None
    parents: dict
    charges: dict

    @property
    def revision(self):
        return self.head["revision"] if self.head else 0

    def sets(self, command):
        requests = dict.fromkeys((p["input_set_id"] for p in self.parents.values()), False)
        requests[command.input_set_id] = command.action
        return tuple(requests.items())


def selection(repo, project, command, operations):
    """A single snapshot defines both the next revision and the charges it may correct."""
    prior = accounting.PRIOR_CHARGES if operations else "NULL"
    columns = _PARENT_COLUMNS + "," if command.parents else ""
    if type(command.action) is not bool:
        raise TypeError("execution authorization action must be a boolean")
    # The bounded parent set supplies both the exact owners and any earlier
    # input generations. Only the current generation can authorize dispatch.
    requested = "SELECT CAST(:set_id AS uuid) AS set_id, CAST(:action AS boolean) AS action"
    selected = parents = parent_hashes = ""
    if command.parents:
        selected = f"""parent_entries AS MATERIALIZED (
            SELECT {",".join(_PARENT_FIELDS)} FROM execution_entries
            WHERE project_id=:p AND run_id=:r AND entry_id=ANY(CAST(:parents AS uuid[]))
        ),"""
        parents = "LEFT JOIN parent_entries e ON true"
        parent_hashes = " || e.owned_hashes"
        requested += (
            " UNION ALL SELECT DISTINCT input_set_id,false FROM parent_entries WHERE input_set_id<>:set_id"
        )
    decision = authorization_for(requested, owning=bool(command.objects))
    params = live.principal(repo, project)
    refs = bindings.collect(command)
    # Resolve parent-owned references first. Joining their bindings here would
    # repeat the same result for every parent, even on purely private transitions.
    sources = "NULL" if command.parents else bindings.selection(refs, command, params)
    sql = f"""{LOCK_MEMBER}, {selected} access_check AS MATERIALIZED ({decision}), basis AS MATERIALIZED (
        SELECT {columns}m.role AS member_role,a.*,({prior}) AS prior_charges,{sources} AS sources,
        EXISTS(SELECT 1 FROM execution_entry_denials
          WHERE project_id=:p AND entry_id=ANY(CAST(:parents AS uuid[]))) OR
        EXISTS(SELECT 1 FROM blob_access_revocations
          WHERE project_id=:p AND sha256=ANY(CAST(:hashes AS text[]){parent_hashes})) AS denied,
        h.*
        FROM evaluation_writing_runs r
        JOIN execution_input_sets s ON s.project_id=r.project_id AND s.run_id=r.run_id AND s.set_id=:set_id
        LEFT JOIN execution_heads h ON h.project_id=r.project_id AND h.run_id=r.run_id
        CROSS JOIN member m
        {parents}
        CROSS JOIN access_check a
        WHERE r.project_id=:p AND r.run_id=:r AND r.actor_id=:actor FOR UPDATE OF r)"""
    params.update(
        r=command.run_id,
        set_id=command.input_set_id,
        action=command.action,
        parents=list(command.parents),
        operations=operations,
        hashes=sorted({obj.reference.sha256 for obj in command.objects.values()}),
    )
    return sql, params, refs


def verify(repo, tx, project, command, rows, refs, head):
    if any(row["denied"] for row in rows):
        raise AccessDenied()
    row = rows[0]
    if not allows_evaluation(repo.purpose, row["member_role"]):
        raise AccessDenied()
    parent_rows = {}
    if command.parents:
        parent_rows = {
            item["parent_entry_id"]: {field: item["parent_" + field] for field in _PARENT_FIELDS}
            for item in rows
            if item["parent_entry_id"] is not None
        }
    if set(parent_rows) != set(command.parents):
        raise ContractError("private_control_owner_mismatch")
    previous = {key: row[key] for key in head} if row["revision"] is not None else None
    result = Basis(previous, parent_rows, row["prior_charges"] or {})
    live.verify_decision(repo, tx, project, result.sets(command), row)
    external = tuple(bindings.external(refs, command, parent_rows))
    bindings.validate(tx, project, command, external, row["sources"])
    return result
