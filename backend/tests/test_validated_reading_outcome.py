"""Native structural proof, legacy adoption and fresh authorization; no paid transport."""

from uuid import uuid4

import pytest
from sqlalchemy import event

from podgen.domain.contracts.common import BlobRef, CodeProducer
from podgen.domain.errors import AccessDenied, Conflict
from podgen.persistence.database import one, query
from podgen.persistence.dependencies import DependencyLedger
from podgen.runtime.evaluation import reading_audit_replay, reading_validation
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.evaluation.reading_outcome import audit_outcome, read_outcome
from tests.support.reading_outcome import native


def count_proofs(repo, project, run_id):
    with repo.database.read_transaction() as tx:
        return one(
            tx,
            "SELECT count(*) n FROM writing_outcome_validations WHERE project_id=:p AND run_id=:r",
            p=project,
            r=run_id,
        )["n"]


def withdraw_blob(repo, project, blob):
    owner = repo.create(
        project,
        "Policy",
        dict(policy_kind="data", rules=dict(owned_blob=blob.model_dump(mode="json"))),
        producer=CodeProducer(
            kind="code", component="outcome-proof-test", build_id="test-only", operation_id=uuid4()
        ),
        operation_id=uuid4(),
        audience="evaluator",
    )
    return DependencyLedger(repo).invalidate(
        project, owner.ref, reason="Exact source withdrawal", category="access"
    )


def test_live_review_and_normal_cold_reads_do_not_replay_rounds(repo, scope, producer, monkeypatch):
    calls = []
    replay = reading_audit_replay.audit_outcome
    monkeypatch.setattr(
        reading_audit_replay, "audit_outcome", lambda *args: (calls.append(1), replay(*args))[1]
    )
    journal, run_id = native(repo, scope, producer, monkeypatch)
    assert not calls and count_proofs(repo, scope[0], run_id) == 1
    statements = []

    def record(conn, cursor, sql, parameters, context, many):
        statements.append(sql)

    event.listen(repo.database.engine, "before_cursor_execute", record)
    try:
        cold = EvaluationJournal(repo, scope[0])
        monkeypatch.setattr(
            cold, "invocation", lambda *args: pytest.fail("ordinary read reconstructed a historical role")
        )
        expected = read_outcome(cold, run_id)
        assert read_outcome(cold, run_id) == expected
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", record)
    assert not calls
    assert not any("data->'state' AS state" in sql for sql in statements)
    assert audit_outcome(journal, run_id) == expected and len(calls) == 1


def test_interrupted_publication_rolls_back_outcome_and_proof(repo, scope, producer, monkeypatch):
    recorded = []
    save = reading_validation._save

    def interrupt(tx, journal, result):
        save(tx, journal, result)
        recorded.append(result.run_id)
        raise RuntimeError("interrupt_after_binding")

    monkeypatch.setattr(reading_validation, "_save", interrupt)
    with pytest.raises(RuntimeError, match="interrupt_after_binding"):
        native(repo, scope, producer, monkeypatch)
    (run_id,) = recorded
    assert count_proofs(repo, scope[0], run_id) == 0
    with repo.database.read_transaction() as tx:
        assert not one(
            tx,
            "SELECT 1 FROM runtime_records WHERE project_id=:p AND record_id=:r",
            p=scope[0],
            r=reading_validation.outcome_ref(run_id).record_id,
        )


def test_legacy_outcome_requires_full_validation_before_its_single_adoption(
    repo, scope, producer, monkeypatch
):
    journal, run_id = native(repo, scope, producer, monkeypatch, legacy=True)
    assert count_proofs(repo, scope[0], run_id) == 0
    calls = []
    replay = reading_audit_replay.audit_outcome
    monkeypatch.setattr(
        reading_audit_replay, "audit_outcome", lambda *args: (calls.append(1), replay(*args))[1]
    )
    expected = read_outcome(journal, run_id)
    assert expected["status"] == "keep" and len(calls) == 1
    assert read_outcome(EvaluationJournal(repo, scope[0]), run_id) == expected and len(calls) == 1
    assert count_proofs(repo, scope[0], run_id) == 1


def test_source_withdrawal_between_audit_and_commit_prevents_proof_publication(
    repo, scope, producer, monkeypatch
):
    journal, run_id = native(repo, scope, producer, monkeypatch, legacy=True)
    blob = BlobRef.model_validate(journal.manifest(run_id)["materials_blob"])
    publish = reading_validation.publish_with_refresh

    def withdraw_then_publish(*args):
        withdraw_blob(repo, scope[0], blob)
        return publish(*args)

    monkeypatch.setattr(reading_validation, "publish_with_refresh", withdraw_then_publish)
    with pytest.raises(AccessDenied):
        read_outcome(journal, run_id)
    assert count_proofs(repo, scope[0], run_id) == 0


def test_proof_never_caches_acl_or_grants_access_after_source_revocation(repo, scope, producer, monkeypatch):
    journal, run_id = native(repo, scope, producer, monkeypatch)
    descriptor = reading_validation.read_descriptor(journal, run_id)
    blob = BlobRef.model_validate(journal.manifest(run_id)["materials_blob"])
    withdraw_blob(repo, scope[0], blob)
    with pytest.raises(AccessDenied):
        descriptor.authorize(journal)
    with pytest.raises(AccessDenied):
        read_outcome(journal, run_id)
    assert count_proofs(repo, scope[0], run_id) == 1


def test_competing_conflicting_proof_is_rejected_without_overwriting_it(repo, scope, producer, monkeypatch):
    journal, run_id = native(repo, scope, producer, monkeypatch, legacy=True)
    publish = reading_validation.publish_with_refresh

    def conflict_then_publish(*args):
        with repo.database.transaction() as tx:
            query(
                tx,
                "INSERT INTO writing_outcome_validations VALUES(:p,:r,:v,'{}'::jsonb,now())",
                p=scope[0],
                r=run_id,
                v=reading_validation.VERSION,
            )
        return publish(*args)

    monkeypatch.setattr(reading_validation, "publish_with_refresh", conflict_then_publish)
    with pytest.raises(Conflict, match="binding_mismatch"):
        read_outcome(journal, run_id)
    with pytest.raises(Conflict, match="binding_mismatch"):
        read_outcome(journal, run_id)


def test_audit_batches_the_two_readings_and_rejects_a_crossed_binding(repo, scope, producer, monkeypatch):
    journal, run_id = native(repo, scope, producer, monkeypatch)
    outcome = read_outcome(journal, run_id)
    original = journal.read_many
    batches = []

    def swap_readings(references):
        payloads = original(references)
        for payload in payloads:
            if "reading_refs" in payload and "decision" in payload and "index" in payload:
                batches.append(payloads)
                refs = payload["reading_refs"]
                refs["reader"], refs["fact"] = refs["fact"], refs["reader"]
        return payloads

    monkeypatch.setattr(journal, "read_many", swap_readings)
    with pytest.raises(Conflict, match="independent_round_reading_mismatch"):
        audit_outcome(journal, run_id)
    assert len(batches) == 1 and len(batches[0]) == 6
    assert read_outcome(journal, run_id) == outcome
