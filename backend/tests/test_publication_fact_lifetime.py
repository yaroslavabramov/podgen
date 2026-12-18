"""Adversarial SQL publication lifetimes; no provider or media processing is involved."""

from dataclasses import replace
from io import BytesIO
from uuid import uuid4

import pytest

from podgen.domain.contracts.common import ArtifactRef, RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.persistence.archive_authorization import archive_write
from podgen.persistence.privacy import revoke_content, withdraw_source
from podgen.persistence.private_journal.contracts import SemanticResult, Step
from podgen.persistence.private_journal.semantic import publish as publish_semantic
from podgen.persistence.private_journal.store import save
from podgen.persistence.read_authorization import authorized_read
from podgen.persistence.repository import Repository
from podgen.persistence.runtime_records import append_runtime
from podgen.runtime.editorial.journal import WritingJournal
from tests.support.private_journal_privacy import private_scope as private_scope


def reference():
    return RuntimeRef(record_kind="tool_execution", record_id=uuid4())


def generation(repo):
    return Repository(repo.database, repo.objects, repo.actor_id)


def blob(repo, project, body):
    return repo.save_blob(project, BytesIO(body), "text/plain")


def event(repo, project, producer):
    owner = repo.create(
        project,
        "Policy",
        dict(policy_kind="data", rules=dict(synthetic="event witness")),
        producer=producer,
        operation_id=uuid4(),
    )
    return withdraw_source(repo, project, owner.ref, reason="SYNTHETIC event witness")


def test_missing_runtime_becomes_readable_in_both_views_after_publication(repo, scope):
    project, missing, public = scope[0], reference(), generation(repo)

    def write(tx):
        with authorized_read(public, tx):
            for reader in (repo, public):
                with pytest.raises(AccessDenied):
                    reader._runtime(tx, project, missing)
            append_runtime(repo, tx, project, missing, dict(text="SYNTHETIC complete publication"))
            for reader in (repo, public):
                reader._runtime(tx, project, missing)

    archive_write(repo, project, write)


def test_missing_artifact_becomes_readable_in_both_views_after_publication(
    repo, scope, producer, monkeypatch
):
    project, public = scope[0], generation(repo)
    missing = ArtifactRef(kind="Policy", artifact_id=uuid4(), revision_id=uuid4())
    identities = iter((missing.revision_id, uuid4()))
    monkeypatch.setattr("podgen.persistence.artifact_writer.uuid4", lambda: next(identities))

    def write(tx):
        with authorized_read(public, tx):
            for reader in (repo, public):
                with pytest.raises(AccessDenied):
                    reader._authorize_artifact(tx, project, missing)
            created = repo._create(
                tx,
                project,
                "Policy",
                dict(policy_kind="data", rules=dict(synthetic="complete artifact publication")),
                producer=producer,
                operation_id=uuid4(),
                artifact_id=missing.artifact_id,
            )
            assert created.ref == missing
            for reader in (repo, public):
                reader._authorize_artifact(tx, project, missing)

    archive_write(repo, project, write)


@pytest.mark.parametrize("mutation", ["withdrawal"])
def test_savepoint_rollback_restores_access_after_a_denial(repo, scope, producer, mutation):
    project, root, public = scope[0], reference(), generation(repo)
    shared = blob(repo, project, b"SYNTHETIC reversible access facts")
    repo.append_runtime(project, root, dict(blob=shared.model_dump(mode="json")))
    owner = repo.create(
        project,
        "Policy",
        dict(policy_kind="data", rules=dict(blob=shared.model_dump(mode="json"))),
        producer=producer,
        operation_id=uuid4(),
    )
    witness = event(repo, project, producer)

    def write(tx):
        with authorized_read(public, tx):
            for reader in (repo, public):
                reader._runtime(tx, project, root)
            with pytest.raises(RuntimeError, match="rollback access"):
                with tx.begin_nested():
                    if mutation == "classification":
                        append_runtime(
                            repo,
                            tx,
                            project,
                            reference(),
                            dict(blob=shared.model_dump(mode="json")),
                            audience="private",
                        )
                    else:
                        revoke_content(tx, project, owner.ref.revision_id, witness, "SYNTHETIC withdrawal")
                        with pytest.raises(AccessDenied):
                            repo._runtime(tx, project, root)
                    with pytest.raises(AccessDenied):
                        public._runtime(tx, project, root)
                    raise RuntimeError("rollback access")
            for reader in (repo, public):
                reader._runtime(tx, project, root)
                reader._check_blob(tx, project, shared)

    archive_write(repo, project, write)


def test_late_semantic_links_require_source_authorization_after_cached_plain_runtime(
    private_scope, monkeypatch
):
    from podgen.persistence.private_journal import semantic_access

    case = private_scope
    command = Step(
        run_id=case.run_id,
        attempt_id=case.run_id,
        operation_id=uuid4(),
        kind="observation",
        last_input_id=case.bound,
    )
    save(WritingJournal(case.repo, case.project), command)
    result, payload = reference(), dict(output="SYNTHETIC semantic result")
    case.repo.append_runtime(case.project, result, payload, audience="private")
    publication = replace(
        command,
        semantic_result=SemanticResult(result, payload),
    )
    checks, original = [], semantic_access.authorize_many

    def authorize(reader, tx, project, requests):
        checks.extend(requests)
        return original(reader, tx, project, requests)

    monkeypatch.setattr(semantic_access, "authorize_many", authorize)

    def write(tx):
        case.repo._runtime(tx, case.project, result)
        assert not checks
        publish_semantic(case.repo, tx, case.project, publication)
        checks.clear()
        case.repo._runtime(tx, case.project, result)
        assert checks == [case.bound]

    archive_write(case.repo, case.project, write)
