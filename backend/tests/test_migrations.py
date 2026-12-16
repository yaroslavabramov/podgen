"""Apply the real migration chain to a separate PostgreSQL database, retaining a v1 artifact."""

from io import BytesIO
from uuid import uuid4

import pytest

from podgen.domain.canonical import content_hash
from podgen.domain.contracts.common import ArtifactRef, ArtifactRevision, CodeProducer, RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.persistence.database import json_text, query
from podgen.persistence.objects import FileObjectStore
from podgen.persistence.publication_rows import timestamp
from podgen.persistence.repository import Repository
from tests.support.migrations import migration_database as migration_database


def insert_v1(tx, project, producer, kind, body, blobs=()):
    ref = ArtifactRef(kind=kind, artifact_id=uuid4(), revision_id=uuid4())
    revision = ArtifactRevision(
        ref=ref,
        project_id=project,
        episode_id=None,
        producer=producer,
        schema_version="1.0",
        created_at=timestamp(),
        payload=body,
        input_refs=[],
        content_hash=content_hash(kind, "1.0", body, [], list(blobs)),
    )
    query(tx, "INSERT INTO artifacts VALUES(:p,:a,:k)", p=project, a=ref.artifact_id, k=kind)
    query(
        tx,
        """INSERT INTO artifact_revisions VALUES(
        :p,:r,:a,:k,NULL,'1.0',CAST(:body AS jsonb),'[]'::jsonb,CAST(:producer AS jsonb),
        :hash,:time,'project',:op,:fp)""",
        p=project,
        r=ref.revision_id,
        a=ref.artifact_id,
        k=kind,
        body=json_text(body),
        producer=json_text(producer),
        hash=revision.content_hash,
        time=revision.created_at,
        op=uuid4(),
        fp="test-only",
    )
    return revision


def test_fresh_database_and_upgrade_preserve_canonical_history(migration_database, tmp_path):
    db, migrate = migration_database
    migrate("0001_core")
    project, actor = uuid4(), uuid4()
    with db.transaction() as tx:
        query(tx, "INSERT INTO projects(project_id,namespace_kind) VALUES(:p,'tenant')", p=project)
        query(tx, "INSERT INTO project_members VALUES(:p,:a,'owner')", p=project, a=actor)
    repo = Repository(db, FileObjectStore(tmp_path / "objects"), actor)
    producer = CodeProducer(
        kind="code", component="migration-test", build_id="test-only", operation_id=uuid4()
    )
    policy = {
        "policy_kind": "data",
        "rules": {"preserve": "ТЕСТ 🛰️е\u0301", "decimal": "9007199254740993.0001"},
    }

    # Seed the schema that existed at 0001. The current writer requires
    # columns added by later revisions, including reference_policy.
    handle = repo.objects.put(project, BytesIO(b"SYNTHETIC legacy revoked bytes"), "text/plain")
    old_refs = []
    with db.transaction() as tx:
        before = insert_v1(tx, project, producer, "Policy", policy)
        query(
            tx,
            "INSERT INTO blobs VALUES(:p,:key,:sha,:n,:m)",
            p=project,
            key=handle.storage_key,
            sha=handle.sha256,
            n=handle.byte_length,
            m=handle.media_type,
        )
        for _index in range(2):
            body = dict(
                code="synthetic-legacy", message="Legacy privacy migration regression", related_refs=[]
            )
            revision = insert_v1(
                tx,
                project,
                producer,
                "DiagnosticArtifact",
                body,
                [dict(purpose="/legacy", hash=handle.sha256)],
            )
            old_refs.append(revision.ref)
            query(
                tx,
                "INSERT INTO artifact_blobs VALUES(:p,:r,:key,'/legacy')",
                p=project,
                r=revision.ref.revision_id,
                key=handle.storage_key,
            )
        query(
            tx,
            "INSERT INTO invalidations VALUES(:p,:id,:r,'SYNTHETIC earlier access withdrawal','access')",
            p=project,
            id=uuid4(),
            r=old_refs[0].revision_id,
        )
    # Old public wrappers of evaluator bytes must be protected by the new migration as well.

    author_blob = repo.objects.put(project, BytesIO(b"SYNTHETIC legitimate author source"), "text/plain")
    gold_blob = repo.objects.put(project, BytesIO(b"SYNTHETIC legacy evaluator-only bytes"), "text/plain")
    author_runtime = RuntimeRef(record_kind="user_input", record_id=uuid4())
    hidden_runtime = RuntimeRef(record_kind="tool_execution", record_id=uuid4())
    old_wrapper = RuntimeRef(record_kind="tool_execution", record_id=uuid4())
    with db.transaction() as tx:
        for blob in (author_blob, gold_blob):
            query(
                tx,
                "INSERT INTO blobs VALUES(:p,:key,:sha,:n,:m)",
                p=project,
                key=blob.storage_key,
                sha=blob.sha256,
                n=blob.byte_length,
                m=blob.media_type,
            )
        for ref, body, audience in [
            (author_runtime, {"blob": author_blob.model_dump(mode="json")}, "project"),
            (
                hidden_runtime,
                {
                    "blob": gold_blob.model_dump(mode="json"),
                    "author_source": author_runtime.model_dump(mode="json"),
                },
                "evaluator",
            ),
            (old_wrapper, {"blob": gold_blob.model_dump(mode="json")}, "project"),
        ]:
            query(
                tx,
                "INSERT INTO runtime_records VALUES(:p,:r,:k,CAST(:body AS jsonb),:aud)",
                p=project,
                r=ref.record_id,
                k=ref.record_kind,
                body=json_text(body),
                aud=audience,
            )
    migrate("head")
    assert repo.get(project, before.ref) == before
    with pytest.raises(AccessDenied):
        repo.read_runtime_blob(project, old_wrapper, gold_blob)
    with pytest.raises(AccessDenied):
        repo.read_runtime_blob(project, hidden_runtime, gold_blob)
    assert (
        repo.read_runtime_blob(project, author_runtime, author_blob) == b"SYNTHETIC legitimate author source"
    )
    evaluation = Repository(db, repo.objects, actor, purpose="evaluation")
    assert (
        evaluation.read_runtime_blob(project, hidden_runtime, gold_blob)
        == b"SYNTHETIC legacy evaluator-only bytes"
    )

    for ref in old_refs:
        with pytest.raises(AccessDenied):
            repo.read_blob(project, ref, handle)
    with pytest.raises(AccessDenied):
        repo.save_blob(project, BytesIO(b"SYNTHETIC legacy revoked bytes"), "text/plain")
    after = repo.create(
        project,
        "Policy",
        {"policy_kind": "data", "rules": {"full_unicode": "\0🛰️"}},
        producer=producer,
        operation_id=uuid4(),
    )
    assert repo.get(project, after.ref).payload["rules"]["full_unicode"] == "\0🛰️"
    migrate("head")
    assert repo.get(project, before.ref).content_hash == before.content_hash


def test_document_index_upgrade_keeps_only_complete_fingerprints(migration_database):
    db, migrate = migration_database
    migrate("0064_master_waveform")
    project = uuid4()
    with db.transaction() as tx:
        query(tx, "INSERT INTO projects(project_id,namespace_kind) VALUES(:p,'tenant')", p=project)
        query(
            tx,
            """INSERT INTO source_search_documents
                 SELECT :p,k,repeat('b',64),1,repeat('c',64),'{}','en',1,true,1
                 FROM (VALUES ('ready'), ('missing')) AS docs(k)""",
            p=project,
        )
        query(
            tx,
            """INSERT INTO source_search_document_chunks
                 SELECT :p,document_key,0,1,'en','','{}','',array_fill(0,ARRAY[384])::vector,
                        CASE WHEN document_key='ready' THEN repeat('a',64) END
                 FROM source_search_documents WHERE project_id=:p""",
            p=project,
        )
    migrate("head")
    with db.read_transaction() as tx:
        for table in ("source_search_documents", "source_search_document_chunks"):
            assert query(
                tx, f"SELECT document_key FROM {table} WHERE project_id=:p", p=project
            ).scalars().all() == ["ready"]
