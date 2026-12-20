"""Fault injection at durable audio boundaries; local media helpers are stubbed, no FFmpeg/SQL/API."""

from copy import deepcopy

import pytest

from podgen.runtime.recording.attempts import OperationLedger, execute_sample, prefix
from tests.support.audio_evaluation import Transport, prepared


def test_success_transfers_result_and_charge_without_rereading_receipt_or_history(monkeypatch):
    journal, config, manifest, cell = prepared(monkeypatch)
    operation = OperationLedger(journal, manifest)
    original = journal.bytes
    monkeypatch.setattr(journal, "bytes", lambda *args: pytest.fail("fresh HTTP reply was already received"))
    transport = Transport()
    result = execute_sample(journal, manifest, cell, config, transport, operation_ledger=operation)
    assert result.status == "completed" and result.attempts_submitted == 1
    assert result.result_ref == journal.ref(prefix(cell["cell_id"], 1) + ":result").model_dump(mode="json")
    assert result.baseline["result"]["cost"]["usd"] == str(result.committed_usd)
    monkeypatch.setattr(
        journal, "attempt_keys", lambda *args: pytest.fail("same operation rediscovered known history")
    )
    assert execute_sample(journal, manifest, cell, config, transport, operation_ledger=operation) == result
    assert transport.calls == 1
    monkeypatch.setattr(journal, "bytes", original)


@pytest.mark.parametrize("error_type", [RuntimeError, ValueError])
@pytest.mark.parametrize(
    "suffix,expected,calls",
    [(":submit", "outcome_unknown", 0), (":receipt", "completed", 1), (":result", "completed", 1)],
)
def test_lost_publication_ack_reusing_same_ledger_reloads_durable_cell(
    monkeypatch, suffix, expected, calls, error_type
):
    journal, config, manifest, cell = prepared(monkeypatch)
    operation = OperationLedger(journal, manifest)
    transport = Transport()
    put = journal.put
    interrupted = False

    def lost(key, value):
        nonlocal interrupted
        reference = put(key, value)
        if key.endswith(suffix) and not interrupted:
            interrupted = True
            raise error_type("committed but acknowledgement lost")
        return reference

    monkeypatch.setattr(journal, "put", lost)
    with pytest.raises(error_type, match="acknowledgement"):
        execute_sample(journal, manifest, cell, config, transport, operation_ledger=operation)
    key = prefix(cell["cell_id"], 1)
    intent = deepcopy(journal.get(key + ":submit"))
    assert operation.is_dirty(cell)
    result = execute_sample(journal, manifest, cell, config, transport, operation_ledger=operation)
    assert result.status == expected and transport.calls == calls
    assert not operation.is_dirty(cell)
    assert operation.totals(journal, manifest)[0] == 1
    assert journal.get(key + ":submit") == intent
    assert execute_sample(journal, manifest, cell, config, transport, operation_ledger=operation) == result
    assert transport.calls == calls
