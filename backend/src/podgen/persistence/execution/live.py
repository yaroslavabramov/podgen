"""Writing steps run for a project member; input sets identify the step's admitted sources."""

INPUT_BATCH = 64


def authorize(repo, tx, project, last_input_id):
    return authorize_many(repo, tx, project, [last_input_id])


def principal(repo, project):
    from podgen.persistence.project_access import PRIVATE_ROLES

    return dict(p=project, actor=repo.actor_id, evaluation_roles=list(PRIVATE_ROLES))


def authorize_many(repo, tx, project, requests):
    repo.authorize_project(tx, project)
    return True
