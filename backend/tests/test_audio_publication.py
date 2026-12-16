"""PostgreSQL and real local media processing, with no paid service."""

from uuid import uuid4

import pytest

from podgen.persistence.database import one
from podgen.runtime.evaluation.audio import journal as storage
from podgen.runtime.evaluation.audio.attempts import OperationLedger, execute_sample, prefix
from tests.support.audio_evaluation import Transport, fixture


def test_processing_commit_rolls_back_as_a_unit_and_ack_loss_recovers_without_redelivery(
    repo, scope, monkeypatch
):
    project, _ = scope
    journal, config, manifest, cell = fixture(
        monkeypatch, journal=storage.AudioJournal(repo, project, uuid4())
    )
    operation = OperationLedger(journal, manifest)
    transport = Transport()
    key = prefix(cell["cell_id"], 1)
    outputs = [key + suffix for suffix in (":decoded", ":result")]
    append = storage.append_evaluation_batch
    derived = []

    def interrupt(repo, tx, project, records):
        append(repo, tx, project, records)
        if records[-1][0] == journal.ref(outputs[-1]):
            assert [ref for ref, _, _ in records] == [journal.ref(name) for name in outputs]
            result = records[-1][1]
            derived.extend(result[k]["sha256"] for k in ("decoded_pcm_blob", "blind_audio_blob"))
            raise InterruptedError("before commit")

    def run():
        return execute_sample(journal, manifest, cell, config, transport, operation_ledger=operation)

    with monkeypatch.context() as fault:
        fault.setattr(storage, "append_evaluation_batch", interrupt)
        with pytest.raises(InterruptedError, match="before commit"):
            run()
    receipt = journal.get(key + ":receipt")
    assert receipt and journal.get(key + ":processing") and operation.is_dirty(cell)
    reported = journal.get(key + ":audio")
    assert reported["usage"] and journal.get_many(outputs) == [None, None]
    with repo.database.read_transaction() as tx:
        assert not one(
            tx, "SELECT 1 FROM blobs WHERE project_id=:p AND sha256=ANY(:hashes)", p=project, hashes=derived
        )

    publish = journal.put_media

    def lose_ack(values, build):
        records = publish(values, build)
        if outputs[-1] in records:
            raise InterruptedError("after commit")
        return records

    monkeypatch.delenv("TEST_SYNTHESIS_KEY")
    with monkeypatch.context() as fault:
        fault.setattr(journal, "put_media", lose_ack)
        with pytest.raises(InterruptedError, match="after commit"):
            run()
    assert all(journal.get_many(outputs)) and operation.is_dirty(cell)
    sample = run()
    assert sample.status == "completed" and sample.attempts_submitted == 1
    assert transport.calls == 1 and journal.get(key + ":receipt") == receipt
    assert journal.get(key + ":audio") == reported
    assert sample.baseline["result"]["decoded_pcm_blob"]["sha256"] == derived[0]
