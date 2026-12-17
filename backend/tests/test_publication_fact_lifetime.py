"""Adversarial SQL publication lifetimes; no provider or media processing is involved."""

from contextlib import ExitStack
from dataclasses import replace
from io import BytesIO
from uuid import uuid4

import pytest

from podgen.domain.contracts.common import ArtifactRef, RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.persistence.archive_authorization import archive_write
from podgen.persistence.classification import classify_evaluator
from podgen.persistence.database import json_text, query
from podgen.persistence.privacy import revoke_content, withdraw_source
from podgen.persistence.private_journal.contracts import SemanticResult, Step
from podgen.persistence.private_journal.semantic import publish as publish_semantic
from podgen.persistence.private_journal.store import save
from podgen.persistence.read_authorization import authorized_read
from podgen.persistence.repository import Repository
from podgen.persistence.runtime_publication import append_evaluation_batch
from podgen.persistence.runtime_records import append_runtime
from podgen.runtime.editorial.journal import WritingJournal
from tests.support.private_journal_privacy import private_scope as private_scope


def reference():
    return RuntimeRef(record_kind="tool_execution", record_id=uuid4())


def generation(repo):
    return Repository(repo.database, repo.objects, repo.actor_id, purpose="generation")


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


@pytest.mark.parametrize("publication", ["scalar", "batch"])
def test_classification_invalidates_both_active_purpose_views(repo, scope, publication):
    project = scope[0]
    shared = blob(repo, project, b"SYNTHETIC formerly public bytes")
    root = reference()
    repo.append_runtime(project, root, dict(blob=shared.model_dump(mode="json")))
    public = generation(repo)

    def write(tx):
        with authorized_read(public, tx):
            for reader in (repo, public):
                reader._runtime(tx, project, root)
                reader._check_blob(tx, project, shared)
            secret = reference()
            payload = dict(blob=shared.model_dump(mode="json"))
            if publication == "scalar":
                append_runtime(repo, tx, project, secret, payload, audience="evaluator")
            else:
                append_evaluation_batch(repo, tx, project, [(secret, payload, False)])
            repo._runtime(tx, project, root)
            repo._check_blob(tx, project, shared)
            with pytest.raises(AccessDenied):
                public._runtime(tx, project, root)
            with pytest.raises(AccessDenied):
                public._check_blob(tx, project, shared)
            with pytest.raises(AccessDenied):
                repo._check_blob(tx, project, shared, public_only=True)

    archive_write(repo, project, write)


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


@pytest.mark.parametrize("depth", [1, 2])
def test_savepoint_rollback_discards_positive_descriptors_and_decisions(repo, scope, depth):
    project, reused, public = scope[0], reference(), generation(repo)
    old = blob(repo, project, b"SYNTHETIC rolled-back topology")
    current = blob(repo, project, b"SYNTHETIC replacement topology")

    def write(tx):
        with authorized_read(public, tx):
            with pytest.raises(RuntimeError, match="rollback publication"):
                with ExitStack() as nested:
                    for _ in range(depth):
                        nested.enter_context(tx.begin_nested())
                    append_runtime(repo, tx, project, reused, dict(blob=old.model_dump(mode="json")))
                    for reader in (repo, public):
                        reader._runtime(tx, project, reused)
                    raise RuntimeError("rollback publication")
            # This must fail at authorization, before any missing payload SELECT.
            for reader in (repo, public):
                with pytest.raises(AccessDenied):
                    reader._runtime(tx, project, reused)
            append_runtime(repo, tx, project, reused, dict(blob=current.model_dump(mode="json")))
            append_runtime(
                repo,
                tx,
                project,
                reference(),
                dict(blob=old.model_dump(mode="json")),
                audience="evaluator",
            )
            # A stale positive descriptor would still bind reused to the protected old SHA.
            for reader in (repo, public):
                reader._runtime(tx, project, reused)
                reader._check_blob(tx, project, current)
            with pytest.raises(AccessDenied):
                public._check_blob(tx, project, old)

    archive_write(repo, project, write)


@pytest.mark.parametrize("mutation", ["classification", "withdrawal"])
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
                            audience="evaluator",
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


def test_metadata_only_evaluator_record_protects_existing_forward_consumer(repo, scope):
    project = scope[0]
    root, consumer = reference(), reference()
    derived = blob(repo, project, b"SYNTHETIC existing consumer bytes")
    with repo.database.transaction() as tx:
        query(
            tx,
            "INSERT INTO runtime_records VALUES(:p,:r,:k,CAST(:body AS json),'project')",
            p=project,
            r=consumer.record_id,
            k=consumer.record_kind,
            body=json_text(dict(parent=root.model_dump(mode="json"), blob=derived.model_dump(mode="json"))),
        )
    public = generation(repo)
    with repo.database.read_transaction() as tx:
        public._check_blob(tx, project, derived)
    repo.append_runtime(project, root, {"text": "private"}, audience="evaluator")
    with repo.database.read_transaction() as tx, pytest.raises(AccessDenied):
        public._check_blob(tx, project, derived)


def test_late_import_alias_reclassification_updates_both_views_without_primary_input_taint(repo, scope):
    project, public = scope[0], generation(repo)
    protected = blob(repo, project, b"SYNTHETIC protected shared SHA")
    derived = blob(repo, project, b"SYNTHETIC late forward derivative")
    primary = blob(repo, project, b"SYNTHETIC unrelated primary input")
    root, late, child, input_ref = (reference() for _ in range(4))
    repo.append_runtime(project, root, dict(blob=protected.model_dump(mode="json")), audience="evaluator")
    repo.append_runtime(project, input_ref, dict(blob=primary.model_dump(mode="json")))

    def write(tx):
        with authorized_read(public, tx):
            for reader in (repo, public):
                reader._check_blob(tx, project, derived)
                reader._runtime(tx, project, input_ref)
            # Legacy imports can create aliases after initial SHA classification.
            for ref, payload in (
                (late, dict(blob=protected.model_dump(mode="json"))),
                (
                    child,
                    dict(
                        parent=late.model_dump(mode="json"),
                        input=input_ref.model_dump(mode="json"),
                        blob=derived.model_dump(mode="json"),
                    ),
                ),
            ):
                query(
                    tx,
                    "INSERT INTO runtime_records VALUES(:p,:r,:k,CAST(:body AS json),'project')",
                    p=project,
                    r=ref.record_id,
                    k=ref.record_kind,
                    body=json_text(payload),
                )
            # Warm after INSERTs, so an unknown-mutation reset cannot substitute for classification reset.
            public._check_blob(tx, project, derived)
            classify_evaluator(tx, project, runtime_id=root.record_id)
            with pytest.raises(AccessDenied):
                public._check_blob(tx, project, derived)
            with pytest.raises(AccessDenied):
                public._runtime(tx, project, child)
            repo._runtime(tx, project, child)
            for reader in (repo, public):
                reader._runtime(tx, project, input_ref)
                reader._check_blob(tx, project, primary)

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
        input_set_id=case.bound["set_id"],
    )
    save(WritingJournal(case.repo, case.project), command)
    result, payload = reference(), dict(output="SYNTHETIC semantic result")
    case.repo.append_runtime(case.project, result, payload, audience="evaluator")
    publication = replace(
        command,
        semantic_result=SemanticResult(result, payload, (command.entry_id,)),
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
        assert checks == [case.bound["set_id"]]

    archive_write(case.repo, case.project, write)


def test_private_checkpoint_protection_invalidates_warm_generic_alias_facts(private_scope, monkeypatch):
    from podgen.persistence.private_journal import privacy
    from podgen.persistence.private_journal.objects import prepare
    from podgen.persistence.publication_scope import owner_for

    case = private_scope
    public = generation(case.repo)
    body = b"SYNTHETIC new private checkpoint bytes with an existing public alias"
    shared = blob(case.repo, case.project, body)
    derived = blob(case.repo, case.project, b"SYNTHETIC public alias forward derivative")
    alias, child = reference(), reference()
    case.repo.append_runtime(case.project, alias, dict(blob=shared.model_dump(mode="json")))
    case.repo.append_runtime(
        case.project,
        child,
        dict(parent=alias.model_dump(mode="json"), blob=derived.model_dump(mode="json")),
    )
    command = Step(
        run_id=case.run_id,
        attempt_id=case.run_id,
        operation_id=uuid4(),
        kind="observation",
        input_set_id=case.bound["set_id"],
        objects=dict(body=prepare(body, case.project)),
    )
    checkpoints = []
    original = privacy.protect_private_owned

    def protect(tx, project, entry_id, values):
        # Use the real commit transaction and mutation; only insert a read probe.
        assert owner_for(tx) is not None
        assert case.repo._read_authorization.get().transaction is tx
        with authorized_read(public, tx):
            # Direct ownership already belongs to the atomic append. The
            # derived bytes change visibility during alias propagation.
            with pytest.raises(AccessDenied):
                public._check_blob(tx, project, shared)
            public._check_blob(tx, project, derived)
            returned = original(tx, project, entry_id, values)
            checkpoints.append(entry_id)
            with pytest.raises(AccessDenied):
                public._check_blob(tx, project, derived)
            case.repo._check_blob(tx, project, derived)
        return returned

    monkeypatch.setattr(privacy, "protect_private_owned", protect)
    save(WritingJournal(case.repo, case.project), command)
    assert checkpoints == [command.entry_id]
    with pytest.raises(AccessDenied):
        public.authorize_runtime(case.project, child)
    case.repo.authorize_runtime(case.project, child)
    # First private ownership must not classify the borrowed generation source.
    assert public.get(case.project, case.source.ref).ref == case.source.ref
