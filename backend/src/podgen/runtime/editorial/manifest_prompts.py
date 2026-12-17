"""Publish all immutable prompt definitions of one writing command atomically."""

from uuid import uuid5

from podgen.domain.contracts.common import CodeProducer
from podgen.persistence.archive_authorization import archive_write
from podgen.persistence.artifact_batch import publish
from podgen.persistence.publication_plan import ArtifactNode, PublicationBatch
from podgen.runtime.requests.compiler import COMPILER_VERSION
from podgen.writing.prompts.composition import read as read_prompt


def publish_prompts(repo, command, templates, versions, recording_roles):
    producer = CodeProducer(
        kind="code",
        component="whole-episode-evaluation",
        build_id=COMPILER_VERSION,
        operation_id=command.run_id,
    )
    # Preserve the first stage's operation ID when a later reading uses the same prompt.
    shared, stages = {}, {}
    for stage in templates:
        stages[stage] = (
            shared.setdefault(versions[stage], stage)
            if command.plan_editorial_policy and stage.startswith("plan")
            else stage
        )
    definitions = {key: templates[key] for key in stages.values()}
    definitions.update((role, read_prompt(role + ".md")) for role in recording_roles)
    nodes = tuple(
        ArtifactNode(
            key=role,
            kind="PromptDefinition",
            payload=dict(
                role=role,
                template=template,
                placeholders=[],
                examples=[],
                compiler_version=COMPILER_VERSION,
            ),
            producer=producer,
            operation_id=uuid5(command.run_id, "prompt:" + role),
        )
        for role, template in definitions.items()
    )
    published = archive_write(
        repo,
        command.project_id,
        lambda tx: publish(repo, tx, command.project_id, PublicationBatch(artifacts=nodes)),
    )
    refs = {key: revision.ref.model_dump(mode="json") for key, revision in published.items()}
    return {stage: refs[key] for stage, key in stages.items()}, {role: refs[role] for role in recording_roles}
