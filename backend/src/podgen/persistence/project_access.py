"""Project membership policy shared by live queries and transaction-scoped reads."""

from podgen.domain.errors import AccessDenied

EVALUATION_ROLES = ("owner", "evaluator", "operator")
WRITE_ROLES = (*EVALUATION_ROLES, "editor")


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
