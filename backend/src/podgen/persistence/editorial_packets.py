"""Publish an immutable admission envelope."""


def publish(repo, project, ref, payload):
    return repo.append_runtime(project, ref, payload, replay=True)
