"""Project membership policy shared by live queries and transaction-scoped reads."""

from podgen.domain.errors import AccessDenied

from .database import one, query

EVALUATION_ROLES = ("owner", "evaluator", "operator")
WRITE_ROLES = (*EVALUATION_ROLES, "editor")

# A write fence without a revision bump. A waiting repeatable-read writer
# must retry rather than rely on a snapshot predating a withdrawal.
_FENCE = "UPDATE projects SET validity_version=validity_version WHERE project_id=:p"


def lock_project(tx, project, *, actor=None):
    if actor is None:
        query(tx, _FENCE, p=project)
        return None
    # A member row can reach FOR SHARE only after the update returned its
    # project. Keep this lock order consistent with withdrawal.
    return one(
        tx,
        f"""WITH pinned AS ({_FENCE} RETURNING project_id)
        SELECT role FROM project_members m JOIN pinned USING(project_id)
        WHERE m.project_id=:p AND m.actor_id=:a FOR SHARE OF m""",
        p=project,
        a=actor,
    )


def allows_evaluation(purpose, role):
    """For membership rows already read in this transaction."""
    return purpose == "evaluation" and role in EVALUATION_ROLES


def require_evaluation(repo, tx, project, *, write=False):
    """Check the current actor on the caller's transaction, including any locked role fact."""
    if (
        repo.purpose != "evaluation"
        or repo.authorize_project(tx, project, write=write) not in EVALUATION_ROLES
    ):
        raise AccessDenied()
