"""Shared execution input sets test inputs and helpers."""

import io
from uuid import uuid4

from podgen.domain.contracts.common import RuntimeRef
from podgen.persistence.execution.inputs import bind
from podgen.persistence.execution.store import append
from tests.support.model_step_publication import setup


def source(repo, project, value=b"SYNTHETIC full source"):
    blob = repo.save_blob(project, io.BytesIO(value), "text/plain")
    ref = RuntimeRef(record_kind="user_input", record_id=uuid4())
    repo.append_runtime(project, ref, dict(blob=blob.model_dump(mode="json")))
    return ref, blob


def inputs(repo, scope, *, generation=False):
    journal, root, *_ = setup(repo, scope)
    ref, blob = source(repo, scope[0])
    bound = bind(
        repo,
        scope[0],
        root["run_id"],
        [dict(purpose="generation" if generation else "evaluation", ref=ref.model_dump(mode="json"))],
    )
    return journal, root, bound, ref, blob


def publish(repo, project, root, bound, payload, blobs=()):
    ref = RuntimeRef(record_kind="tool_execution", record_id=uuid4())
    from podgen.persistence.execution.inputs import publish_with_refresh

    publish_with_refresh(
        repo,
        project,
        lambda tx: append(repo, tx, project, root["run_id"], bound["set_id"], [(ref, payload, False)], blobs),
    )
    return ref
