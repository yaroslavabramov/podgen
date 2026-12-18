"""Overlapping speech submissions share one durable budget and dispatch fence."""

from decimal import Decimal
from threading import Event, get_ident
from uuid import uuid4

import pytest

from podgen.domain import dispatch
from podgen.domain.errors import ContractError
from podgen.episodes.production.synthesis import synthesize
from podgen.runtime.recording.accounting import OperationLedger
from podgen.runtime.recording.sample_delivery import prefix
from tests.support.audio_evaluation import Transport, prepared


def parts(monkeypatch):
    journal, config, manifest, cell = prepared(monkeypatch)
    cells = [dict(cell, cell_id=str(uuid4())) for _ in range(3)]
    manifest["cells"] = cells
    return journal, config, manifest, cells


@pytest.mark.parametrize("limit,expected", [("0.50", 1), ("0.51", 3)])
def test_waits_for_actual_cost_before_refusing_or_admitting_another_part(monkeypatch, limit, expected):
    journal, config, manifest, cells = parts(monkeypatch)
    config = config.model_copy(update={"max_cost_usd": limit})
    ledger = OperationLedger(journal, manifest)
    speech = Transport()
    reservation = Decimal(config.profiles[0].reservation_usd)

    def check(kind, identity):
        assert kind == "audio_submit"
        assert ledger.committed + reservation <= Decimal(limit)

    with dispatch.bind(check):
        if expected == 1:
            with pytest.raises(ContractError, match="episode_audio_budget_exhausted"):
                synthesize(ledger, config, speech, cells)
        else:
            assert len(synthesize(ledger, config, speech, cells)) == expected
            assert all(journal.get(prefix(c["cell_id"], 1) + ":budget") is None for c in cells)
    assert speech.calls == expected
    assert ledger.committed == sum(result[1] for result in ledger.cells.values()) < Decimal(limit)


def test_pause_during_first_request_captures_it_and_resume_only_pays_for_missing_parts(monkeypatch):
    journal, config, manifest, cells = parts(monkeypatch)
    owner = get_ident()
    stopped = Event()

    class Speech(Transport):
        def submit(self, request, credential):
            assert dispatch.is_hosted() and get_ident() != owner
            assert stopped.wait(timeout=5)
            return super().submit(request, credential)

    def pause(kind, identity):
        assert get_ident() == owner
        if cells[1]["cell_id"] in identity:
            stopped.set()
            raise dispatch.DispatchStopped("paused")

    speech = Speech()
    with dispatch.bind(pause, hosted=True), pytest.raises(dispatch.DispatchStopped, match="paused"):
        synthesize(OperationLedger(journal, manifest), config, speech, cells)
    assert speech.calls == 1
    assert journal.get(prefix(cells[0]["cell_id"], 1) + ":result")
    assert not journal.get(prefix(cells[1]["cell_id"], 1) + ":submit")
    with dispatch.bind(lambda *_: None, hosted=True):
        results = synthesize(OperationLedger(journal, manifest), config, speech, cells)
    assert [r.cell_id for r in results] == [c["cell_id"] for c in cells]
    assert speech.calls == 3


def test_repair_uses_new_takes_in_script_order_and_reuses_them_on_resume(monkeypatch):
    journal, config, manifest, cells = parts(monkeypatch)
    speech = Transport()
    ledger = OperationLedger(journal, manifest)
    original = synthesize(ledger, config, speech, cells)
    repair = [cells[0], cells[2]]
    reason = "fidelity_automatic_repair:test"
    results = synthesize(ledger, config, speech, repair, repair_reason=reason)
    assert [sample.baseline["take"] for sample in results] == [2, 2]
    assert [sample.cell_id for sample in results] == [sample.cell_id for sample in original[::2]]
    resumed = OperationLedger(journal, manifest)
    assert synthesize(resumed, config, speech, repair, repair_reason=reason) == results
    assert speech.calls == 5


def test_incomplete_reply_stops_new_spending_and_preserves_other_inflight_result(monkeypatch):
    from podgen.audio.http import HttpReceipt

    journal, config, manifest, cells = parts(monkeypatch)
    second_started, failure_saved = Event(), Event()
    put = journal.put

    def save(key, value):
        ref = put(key, value)
        if key.endswith(":failure"):
            failure_saved.set()
        return ref

    monkeypatch.setattr(journal, "put", save)
    cells[0]["request"] = dict(cells[0]["request"], headers={"part": "first"})

    class Speech(Transport):
        def submit(self, request, credential):
            if request.headers.get("part") == "first":
                assert second_started.wait(timeout=5)
                return HttpReceipt(0, {}, b"", 100, complete=False, error="ReadTimeout")
            second_started.set()
            assert failure_saved.wait(timeout=5)
            return super().submit(request, credential)

    speech = Speech()
    for _ in range(2):
        with pytest.raises(ContractError, match="episode_audio_outcome_unknown"):
            synthesize(OperationLedger(journal, manifest), config, speech, cells)
        assert journal.get(prefix(cells[1]["cell_id"], 1) + ":result")
        assert journal.get(prefix(cells[2]["cell_id"], 1) + ":submit") is None
        assert OperationLedger(journal, manifest).attempts == 2
