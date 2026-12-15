"""Read one checkpoint's head, immutable parents and live denials together."""

from uuid import UUID

from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.persistence.access_facts import access_facts
from podgen.persistence.database import query
from podgen.persistence.project_access import allows_evaluation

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
_COLLISION = """EXISTS(SELECT 1 FROM runtime_records
    WHERE project_id=:p AND record_id=ANY(CAST(:aliases AS uuid[]))) OR
    EXISTS(SELECT 1 FROM execution_entries
    WHERE project_id=:p AND archive_ids && CAST(:aliases AS uuid[]))"""


def load(repo, tx, project, command, *, lock, prepared=None):
    # Only the immutable parent descriptors survive upload. Both snapshots check
    # entry and hash denials, run ownership and the caller's current membership.
    read_parents = prepared is None and bool(command.parents)
    hashes = {obj.reference.sha256 for obj in command.objects.values()}
    if prepared:
        hashes.update(sha for row in prepared.values() for sha in row["owned_hashes"])
    aliases = [UUID(str(view["record_id"])) for view in command.views] if lock else []
    columns = _PARENT_COLUMNS + "," if read_parents else ""
    parents = (
        """LEFT JOIN execution_entries e ON e.project_id=r.project_id AND e.run_id=r.run_id
           AND e.entry_id=ANY(CAST(:parents AS uuid[]))"""
        if read_parents
        else ""
    )
    parent_hashes = " || e.owned_hashes" if read_parents else ""
    membership = "" if lock else "JOIN project_members m ON m.project_id=r.project_id AND m.actor_id=:actor"
    result = query(
        tx,
        f"""SELECT {columns}r.actor_id AS owner_actor_id,r.execution_storage AS run_storage,
        {"NULL" if lock else "m.role"} AS member_role,
        {_COLLISION if aliases else "false"} AS collision,
        EXISTS(SELECT 1 FROM execution_entry_denials
          WHERE project_id=:p AND entry_id=ANY(CAST(:parents AS uuid[]))) OR
        EXISTS(SELECT 1 FROM blob_access_revocations
          WHERE project_id=:p AND sha256=ANY(CAST(:hashes AS text[]){parent_hashes})) AS denied,
        h.*
        FROM evaluation_writing_runs r
        JOIN execution_input_sets s ON s.project_id=r.project_id AND s.run_id=r.run_id AND s.set_id=:set_id
        LEFT JOIN execution_heads h ON h.project_id=r.project_id AND h.run_id=r.run_id
        {membership}
        {parents}
        WHERE r.project_id=:p AND r.run_id=:r
        {"FOR UPDATE OF r" if lock else ""}""",
        p=project,
        r=command.run_id,
        set_id=command.input_set_id,
        actor=repo.actor_id,
        parents=list(command.parents),
        hashes=list(hashes),
        aliases=aliases,
    )
    rows = result.mappings().all()
    if not rows or any(row["denied"] for row in rows):
        raise AccessDenied()
    row = rows[0]
    if not lock:
        access_facts(repo, tx).roles[project] = dict(role=row["member_role"])
    role = repo.authorize_project(tx, project, write=True)
    if not allows_evaluation(repo.purpose, role) or row["owner_actor_id"] != repo.actor_id:
        raise AccessDenied()
    if row["run_storage"] != "private/3" and not (
        command.kind == "legacy_adopted" and row["run_storage"] == "legacy"
    ):
        raise AccessDenied()
    if row["collision"] and (row["revision"] or 0) == command.expected_revision:
        raise Conflict("private_archive_reference_already_owned")
    if read_parents:
        prepared = {
            item["parent_entry_id"]: {field: item["parent_" + field] for field in _PARENT_FIELDS}
            for item in rows
        }
    if set(prepared or ()) != set(command.parents):
        raise ContractError("private_control_owner_mismatch")
    # The command's input set belongs to this run by the inner join. Every
    # parent has the same guarantee via the immutable entry's composite FK.
    head = None
    if row["revision"] is not None:
        head = {
            name: value
            for name, value in row.items()
            if not name.startswith("parent_")
            and name not in {"owner_actor_id", "run_storage", "member_role", "denied", "collision"}
        }
    return head, prepared or {}
