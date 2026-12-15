"""Shared private journal privacy test inputs and helpers."""

import io
from types import SimpleNamespace
from uuid import uuid4

import pytest

from podgen.domain.contracts.common import RuntimeRef
from podgen.persistence.database import query
from podgen.persistence.execution.inputs import bind


@pytest.fixture
def private_scope(repo, scope, producer):
    project = scope[0]
    source_blob = repo.save_blob(project, io.BytesIO(b"SYNTHETIC borrowed source stays public"), "text/plain")
    source = repo.create(
        project,
        "Policy",
        dict(policy_kind="data", rules=dict(blob=source_blob.model_dump(mode="json"))),
        producer=producer,
        operation_id=uuid4(),
    )
    manifest = RuntimeRef(record_kind="context_assembly", record_id=uuid4())
    repo.append_runtime(project, manifest, dict(synthetic=True), audience="evaluator")
    run_id = uuid4()
    with repo.database.transaction() as tx:
        query(
            tx,
            """INSERT INTO evaluation_writing_runs
            (project_id,run_id,actor_id,input_fingerprint,manifest_id,status,execution_storage)
            VALUES(:p,:r,:actor,'synthetic',:manifest,'prepared','private/3')""",
            p=project,
            r=run_id,
            actor=repo.actor_id,
            manifest=manifest.record_id,
        )
    row = bind(repo, project, run_id, [dict(purpose="generation", ref=source.ref.model_dump(mode="json"))])
    return SimpleNamespace(
        repo=repo,
        project=project,
        run_id=run_id,
        bound=row,
        source=source,
        source_blob=source_blob,
        producer=producer,
        revision=0,
    )
