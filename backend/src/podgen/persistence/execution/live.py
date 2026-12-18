"""Writing steps run for a project member; input sets identify the step's admitted sources."""

from podgen.domain.errors import AccessDenied

INPUT_BATCH = 64


def authorize(repo, tx, project, last_input_id):
    return authorize_many(repo, tx, project, [last_input_id])


def principal(repo, project):
    from podgen.persistence.project_access import PRIVATE_ROLES

    return dict(p=project, actor=repo.actor_id, evaluation_roles=list(PRIVATE_ROLES))


def decision(repo, project, requests):
    if repo.in_workspace(project):
        return "SELECT true AS allowed", dict(p=project)
    return (
        "SELECT EXISTS(SELECT FROM project_members WHERE project_id=:p AND actor_id=:actor) AS allowed",
        dict(p=project, actor=repo.actor_id),
    )


def check_result(row):
    if not row or not row["allowed"]:
        raise AccessDenied()


def verify_decision(repo, tx, project, requests, row):
    check_result(row)


def authorize_many(repo, tx, project, requests):
    repo.authorize_project(tx, project)
    return True
