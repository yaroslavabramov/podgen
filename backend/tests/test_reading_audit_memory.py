"""A recheck keeps earlier read receipts in full and shares an H alias only for identical receipts."""

from copy import deepcopy

from podgen.runtime.editorial.reading_audit.memory import project
from tests.support.reading_audit_memory import setup


def test_only_identical_retained_receipts_share_an_h_alias(monkeypatch):
    m, current, index = setup(monkeypatch)
    read = current["E1"]
    previous = {
        "previous:H1": deepcopy(read),
        "current:E1": deepcopy(read),
        "current:E2": dict(
            deepcopy(read), event_ref=dict(record_kind="tool_execution", record_id="distinct-receipt")
        ),
    }
    refs, retained = project(previous, m, index)
    assert refs["previous:H1"] == refs["current:E1"]
    assert refs["current:E2"] != refs["current:E1"]
    assert len(retained) == 2
    assert retained[refs["current:E2"]["evidence_id"]]["event_ref"]["record_id"] == "distinct-receipt"
