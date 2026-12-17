"""Malformed optional call projections must never erase received provider bytes."""

import json
from types import SimpleNamespace

import pytest

from podgen.domain.contracts.common import BlobRef, RuntimeRef
from podgen.runtime.editorial.invocation.gateway import ModelGateway
from podgen.runtime.models.contracts import WireReply
from tests.support.model_step_publication import run, setup


@pytest.mark.parametrize(
    "malformed", ["nul_id", "nul_name", "surrogate_id", "surrogate_name", "oversized_id", "duplicate"]
)
def test_full_raw_response_survives_unsupported_call_projection(repo, scope, malformed):
    journal, root, tj, turn, phase, snapshot, manifest, profile, limits, _ = setup(repo, scope)
    call = dict(type="function_call", call_id="synthetic_call", name="read_source", arguments="{}")
    if malformed == "nul_id":
        call["call_id"] = "bad\0id"
    elif malformed == "nul_name":
        call["name"] = "bad\0name"
    elif malformed == "surrogate_id":
        call["call_id"] = "bad\ud800id"
    elif malformed == "surrogate_name":
        call["name"] = "bad\ud800name"
    elif malformed == "oversized_id":
        call["call_id"] = "large-id-" * 2000
    output = [call, call] if malformed == "duplicate" else [call]
    raw = json.dumps(
        dict(
            id="resp_synthetic",
            model=snapshot[0]["model"],
            metadata=snapshot[0]["metadata"],
            status="completed",
            output=output,
            usage=dict(input_tokens=100, output_tokens=10),
        ),
        ensure_ascii=True,
    ).encode()
    provider = SimpleNamespace(submit=lambda *args, **kwargs: WireReply(raw))
    run(
        ModelGateway(tj, lambda _: provider),
        turn,
        profile,
        limits,
        prepared_phase=phase,
        request_snapshot=snapshot,
        manifest_snapshot=manifest,
    )
    event = next(row for row in journal.events(root) if row["event_kind"] == "provider_response")
    ref = RuntimeRef(record_kind="tool_execution", record_id=event["record_id"])
    record = journal.read(ref)
    assert journal.read_blob(ref, BlobRef.model_validate(record["response_blob"])) == raw
    assert not any(row["event_kind"] == "source_tool_call" for row in journal.events(root))
    assert journal.read(RuntimeRef(record_kind="tool_execution", record_id=turn["request_record_id"]))
