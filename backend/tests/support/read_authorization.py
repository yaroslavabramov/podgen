"""Shared read authorization test inputs and helpers."""

import io
from uuid import uuid4

from podgen.domain.contracts.common import RuntimeRef


def diamond(repo, project, depth=6):
    blob = repo.save_blob(project, io.BytesIO(b"SYNTHETIC private authorization graph"), "text/plain")
    leaf = RuntimeRef(record_kind="user_input", record_id=uuid4())
    repo.append_runtime(project, leaf, dict(blob=blob.model_dump(mode="json")))
    previous = [leaf, leaf]
    nodes = [leaf]
    for _ in range(depth):
        current = []
        for _ in range(2):
            ref = RuntimeRef(record_kind="user_input", record_id=uuid4())
            repo.append_runtime(
                project,
                ref,
                dict(left=previous[0].model_dump(mode="json"), right=previous[1].model_dump(mode="json")),
            )
            current.append(ref)
            nodes.append(ref)
        previous = current
    root = RuntimeRef(record_kind="user_input", record_id=uuid4())
    repo.append_runtime(
        project,
        root,
        dict(left=previous[0].model_dump(mode="json"), right=previous[1].model_dump(mode="json")),
    )
    return root, leaf, blob, nodes + [root]
