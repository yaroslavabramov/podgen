"""Runs whose saved work a run explicitly continues; their private entries remain citable under their access."""

from uuid import UUID

from podgen.persistence.database import one

PARENTS = ("editorial_parent_run_id", "material_parent_run_id", "planning_parent_run_id")


def lineage(tx, project, run_id):
    """This run first, then every continued ancestor, from immutable manifests."""
    runs, pending = [run_id], [run_id]
    while pending:
        row = one(
            tx,
            """SELECT r.payload FROM evaluation_writing_runs w
            JOIN runtime_records r ON r.project_id=w.project_id AND r.record_id=w.manifest_id
            WHERE w.project_id=:p AND w.run_id=:r""",
            p=project,
            r=pending.pop(),
        )
        command = (row["payload"] or {}).get("command", {}) if row else {}
        for key in PARENTS:
            parent = command.get(key)
            if parent is not None and UUID(parent) not in runs:
                runs.append(UUID(parent))
                pending.append(UUID(parent))
    return runs
