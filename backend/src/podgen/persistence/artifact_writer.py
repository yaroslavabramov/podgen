"""Scalar compatibility adapter to the common bounded artifact publisher."""

from uuid import uuid4

from .archive_authorization import archive_write
from .artifact_preparation import prepare


def publish_revision(repo, project_id, kind, payload, *, input_refs=(), audience="project", **options):
    """Finish object I/O and consume one-shot inputs before any SQL retry."""
    prepared = prepare(repo, project_id, kind, payload, audience=audience)
    references = tuple(input_refs)

    def write(tx):
        return create_revision(
            repo,
            tx,
            project_id,
            kind,
            payload,
            input_refs=references,
            audience=audience,
            prepared=prepared,
            **options,
        )

    return archive_write(repo, project_id, write)


def create_revision(
    repo,
    tx,
    project_id,
    kind,
    payload,
    *,
    producer,
    operation_id,
    input_refs=(),
    artifact_id=None,
    episode_id=None,
    audience="project",
    streaming=False,
    prepared=None,
):
    from .artifact_batch import publish
    from .publication_plan import ArtifactNode, PublicationBatch

    node = ArtifactNode(
        "artifact",
        kind,
        payload,
        producer,
        operation_id,
        input_refs=tuple(input_refs),
        artifact_id=artifact_id,
        episode_id=episode_id,
        audience=audience,
        streaming=streaming,
        revision_id=uuid4(),
    )
    return publish(repo, tx, project_id, PublicationBatch(artifacts=(node,), prepared=prepared))[node.key]
