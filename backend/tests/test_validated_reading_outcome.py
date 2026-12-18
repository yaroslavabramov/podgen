"""Published scripts and explicit editorial audits."""

from uuid import uuid4

import pytest

from podgen.domain.contracts.common import BlobRef, CodeProducer
from podgen.domain.errors import AccessDenied, Conflict
from podgen.persistence.database import one
from podgen.persistence.privacy import withdraw_source
from podgen.runtime.editorial import reading_validation
from podgen.runtime.editorial.reading_outcome import audit_outcome, read_outcome
from tests.support.reading_outcome import native


def withdraw_blob(repo, project, blob):
    owner = repo.create(
        project,
        "Policy",
        dict(policy_kind="data", rules=dict(owned_blob=blob.model_dump(mode="json"))),
        producer=CodeProducer(
            kind="code", component="outcome-proof-test", build_id="test-only", operation_id=uuid4()
        ),
        operation_id=uuid4(),
        audience="private",
    )
    return withdraw_source(repo, project, owner.ref, reason="Exact source withdrawal")


def test_interrupted_publication_rolls_back_both_result_and_terminal_review(
    repo, scope, producer, monkeypatch
):
    recorded = []
    publish = reading_validation.append_evaluation_batch

    def interrupt(repo, tx, project, records):
        publish(repo, tx, project, records)
        recorded.extend(ref.record_id for ref, _, _ in records)
        raise RuntimeError("after publishing result")

    monkeypatch.setattr(reading_validation, "append_evaluation_batch", interrupt)
    with pytest.raises(RuntimeError, match="after publishing result"):
        native(repo, scope, producer, monkeypatch)
    assert len(recorded) == 2
    with repo.database.read_transaction() as tx:
        assert not one(
            tx,
            "SELECT 1 FROM runtime_records WHERE project_id=:p AND record_id=ANY(:ids)",
            p=scope[0],
            ids=recorded,
        )


def test_reading_a_published_outcome_respects_withdrawal(repo, scope, producer, monkeypatch):
    journal, run_id = native(repo, scope, producer, monkeypatch)
    assert read_outcome(journal, run_id)["status"] == "keep"
    blob = BlobRef.model_validate(journal.manifest(run_id)["materials_blob"])
    withdraw_blob(repo, scope[0], blob)
    with pytest.raises(AccessDenied):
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
