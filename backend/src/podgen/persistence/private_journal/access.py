"""Live run/input/entry access. Immutable locators never grant byte access."""

from podgen.domain.errors import AccessDenied
from podgen.persistence.database import one
from podgen.persistence.project_access import allows_evaluation
from podgen.persistence.read_authorization import checked_node


def run_access(repo, tx, project, run_id, *, write=False):
    role = repo.authorize_project(tx, project, write=write)
    row = checked_node(
        repo,
        tx,
        ("private_run_owner", project, run_id),
        lambda: one(
            tx,
            "SELECT actor_id FROM evaluation_writing_runs WHERE project_id=:p AND run_id=:r",
            p=project,
            r=run_id,
        ),
    )
    if row is None or not allows_evaluation(repo.purpose, role):
        raise AccessDenied()
    if write and row["actor_id"] != repo.actor_id:
        raise AccessDenied()
    return row
