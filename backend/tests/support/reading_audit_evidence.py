"""Shared reading audit evidence test inputs and helpers."""

from types import SimpleNamespace as NS
from uuid import uuid4

from podgen.domain.contracts.common import RuntimeRef
from podgen.runtime.evaluation.reading_audit import evidence
from podgen.writing.source_tools import SourceCorpus
from tests.support.frozen_source_tools import materials, read


def catalog(monkeypatch):
    m = materials()
    m.documents[0].ref = RuntimeRef(record_kind="tool_execution", record_id=uuid4())
    corpus = SourceCorpus(m)
    passage = read(corpus, 9)["passage"]
    root = dict(invocation_id=uuid4(), request_record_id=uuid4(), operation_kind="role")
    turn = dict(
        turn_index=0,
        status="response_completed",
        request_record_id=uuid4(),
        invocation_id=uuid4(),
        provider_response_id="resp_read",
    )
    ref = RuntimeRef(record_kind="tool_execution", record_id=root["request_record_id"]).model_dump(
        mode="json"
    )
    event = dict(
        _record_id=uuid4(),
        invocation_id=str(root["invocation_id"]),
        request_ref=ref,
        data=dict(name="read_source", turn_index=0, result=dict(passage=passage)),
    )
    payload = dict(
        evidence=[dict(source="Book", text="Old card.", supports=[])],
        audit_context=dict(packet_evidence_index=[dict(evidence_id="B1", path="/evidence/0")]),
    )
    journal = NS(read=lambda ref: dict(context={}), request=lambda row: payload)
    monkeypatch.setattr(evidence, "request_payload", lambda body: body)
    monkeypatch.setattr(evidence, "lineage", lambda journal, root: [root])
    monkeypatch.setattr(evidence.model_turns, "rows", lambda journal, root: [turn])
    monkeypatch.setattr(evidence.model_turns, "events", lambda *a, **k: [event])
    index = {row["key"]: row for row in evidence.snapshots(m)}
    return m, corpus, root, turn, event, journal, index
