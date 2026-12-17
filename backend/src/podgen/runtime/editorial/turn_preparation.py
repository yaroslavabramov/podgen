"""Physical candidate bytes join their submission."""

import json
from uuid import uuid5

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict

from .physical_turn import descriptor, invocation


def stage_candidate(phase, body, index, original, *, admission_refs=()):
    phase.turn_index = index
    root = phase.root
    identity = uuid5(root["invocation_id"], f"source-turn:{index}")
    blob = phase.blob(json.dumps(body, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode())
    ref = RuntimeRef(record_kind="tool_execution", record_id=uuid5(identity, f"request/3/{blob.sha256}"))
    turn = dict(
        root,
        project_id=phase.journal.project,
        invocation_id=identity,
        root_invocation_id=root["invocation_id"],
        turn_index=index,
        status="prepared",
        request_record_id=ref.record_id,
        input_tokens=None,
        output_tokens=None,
        provider_response_id=None,
        output_record_id=None,
        attempt_index=0,
    )
    turn.pop("response_record_id", None)
    context = dict(
        original["context"],
        source_tool_turn=dict(root_invocation_id=str(root["invocation_id"]), turn_index=index),
    )
    record = dict(
        contract="model-request-v1",
        invocation_id=str(identity),
        run_id=str(root["run_id"]),
        stage=root["stage"],
        request_blob=blob.model_dump(mode="json"),
        request_hash=blob.sha256,
        context=context,
    )
    overrides = dict(source_tool_turn=context["source_tool_turn"])
    if admission_refs:
        overrides["runtime_admission_refs"] = [ref.model_dump(mode="json") for ref in admission_refs]
        record["context"].update(overrides)
    canonical = {key: value for key, value in record.items() if key != "context"}
    canonical.update(
        context_parent_ref=RuntimeRef(
            record_kind="tool_execution", record_id=root["request_record_id"]
        ).model_dump(mode="json"),
        context_overrides=overrides,
    )
    phase.record(canonical, record_id=ref.record_id, replay=True)
    phase.physical = descriptor(turn)
    return turn, (body, record)


def stage_prepare(owner, body, *, admission_refs=(), original_record=None, retained=None):
    execution = owner.journal.execution
    if owner.saved is None:
        previous = owner._row()
    else:
        saved = owner.saved.get(owner.index)
        previous = invocation(owner.root, saved) if saved else None
    if previous is not None:
        snapshot = retained or owner.journal.request_snapshot(previous)
        if snapshot[0] != body:
            raise Conflict("source_tool_turn_request_changed")
        return previous, None, snapshot
    execution.prepare(owner.root["run_id"], evaluation=admission_refs)
    phase = owner.publication(owner.root)
    original = (
        original_record
        if original_record is not None
        else owner.journal.read(
            RuntimeRef(record_kind="tool_execution", record_id=owner.root["request_record_id"])
        )
    )
    turn, snapshot = stage_candidate(phase, body, owner.index, original, admission_refs=admission_refs)
    phase.invocation = turn
    return turn, phase, snapshot
