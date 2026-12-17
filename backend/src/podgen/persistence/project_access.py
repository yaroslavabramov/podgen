"""Project membership policy shared by live queries and transaction-scoped reads."""

from podgen.domain.errors import AccessDenied

from .database import one, query

EVALUATION_ROLES = ("owner", "evaluator", "operator")
WRITE_ROLES = (*EVALUATION_ROLES, "editor")

# PostgreSQL creates a row version so a waiting repeatable-read writer
# must retry rather than rely on a snapshot predating a withdrawal.
_FENCE = "UPDATE projects SET project_id=project_id WHERE project_id=:p"


PIN_PROJECT = f"{_FENCE} RETURNING project_id"


def member_sql(repo, project, *, pinned=False):
    """Only standalone actors have mutable project roles. The project lock
    still orders source withdrawals and concurrent writes for both callers.
    """
    if repo.in_workspace(project):
        return "SELECT 'evaluator'::text AS role" + (" FROM pinned" if pinned else "")
    if pinned:
        return """SELECT role FROM project_members m JOIN pinned USING(project_id)
                  WHERE m.project_id=:p AND m.actor_id=:actor FOR SHARE OF m"""
    return "SELECT role FROM project_members WHERE project_id=:p AND actor_id=:actor"


def locked_member(repo, project):
    return f"pinned AS ({PIN_PROJECT}), member AS MATERIALIZED ({member_sql(repo, project, pinned=True)})"


def lock_project(tx, project, *, repo=None):
    if repo is None:
        query(tx, _FENCE, p=project)
        return None
    return one(
        tx, f"WITH {locked_member(repo, project)} SELECT role FROM member", p=project, actor=repo.actor_id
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
