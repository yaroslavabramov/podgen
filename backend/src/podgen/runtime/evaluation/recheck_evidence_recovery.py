"""One explicit retry of a factual recheck whose first request did not fit the model window.

The original request, its count and its failure stay unchanged. The authorized attempt carries
the same request with the bounded evidence projection in place of the unbounded one, and
the run manifest keeps its pin; only this attempt reads previous evidence the bounded way.
"""

from copy import deepcopy
from uuid import uuid5

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict
from podgen.runtime.editorial import model_turns
from podgen.runtime.editorial.contracts import RunFailure
from podgen.runtime.editorial.reading_audit.source import RECHECK_RETRY as KIND
from podgen.runtime.editorial.reading_workflow import base_stage
from podgen.writing.reading_audit.recheck_evidence_budget import VERSION as EVIDENCE_VERSION
from podgen.writing.reading_audit.recheck_evidence_budget import from_manifest as evidence_from_manifest

AUTHORIZATION = "recheck-evidence-retry/1"
UNFIT = "checkpoint_does_not_fit_model_window"


def eligible(journal, run_id, stage):
    """The stage's current attempt is a recheck that stopped before its first request was sent."""
    if base_stage(stage) != "fact-review" or stage == base_stage(stage):
        return None
    if evidence_from_manifest(journal.manifest(run_id)) == EVIDENCE_VERSION:
        return None
    current = journal.invocation(run_id, stage)
    if current is None or current["attempt_kind"] == KIND or current["status"] == "completed":
        return None
    turns = model_turns.rows(journal, current)
    if len(turns) != 1 or turns[0]["turn_index"] != 0 or turns[0].get("provider_response_id"):
        return None
    if any(e["event_kind"] == "submit_intent" for e in journal.events(current)):
        return None
    unfinished = [e for e in journal.events(current) if e["event_kind"] == "source_context_unfinished"]
    if not unfinished:
        return None
    data = journal.read(RuntimeRef(record_kind="tool_execution", record_id=unfinished[-1]["record_id"]))[
        "data"
    ]
    if data.get("reason") != UNFIT or data.get("turn_index") != 0:
        return None
    return current, unfinished[-1]


def authorize(journal, command, stage, materials, script, script_ref, *, guard):
    from podgen.runtime.editorial.reading_audit.source import prepare

    found = eligible(journal, command.run_id, stage)
    rows = journal.attempts(command.run_id, stage)
    child = next((r for r in rows if r["attempt_kind"] == KIND), None)
    if child is not None:
        return child
    if found is None:
        raise RunFailure("recheck_evidence_retry_not_eligible", run_id=command.run_id)
    target, failure = found
    manifest = journal.manifest(command.run_id)
    audit = prepare(
        journal, command.run_id, stage, manifest, materials, script, script_ref, bounded_evidence=True
    )
    original = journal.read(RuntimeRef(record_kind="tool_execution", record_id=target["request_record_id"]))
    old_audit = prepare(
        journal, command.run_id, stage, manifest, materials, script, script_ref, bounded_evidence=False
    )
    if original["context"].get("reading_audit") != old_audit.binding:
        raise Conflict("recheck_evidence_retry_binding_mismatch")
    body = deepcopy(journal.request(target))
    replace_previous_evidence(body, old_audit.view, audit.view)
    new_id = uuid5(target["invocation_id"], "recheck-evidence-retry:1")
    index = target["attempt_index"] + 1
    body["metadata"].update(
        podgen_invocation_id=str(new_id),
        podgen_attempt_index=str(index),
        podgen_parent_invocation_id=str(target["invocation_id"]),
    )
    context = deepcopy(original["context"])
    context["reading_audit"] = audit.binding
    guard()
    return journal.prepare(
        command.run_id,
        stage,
        body,
        context,
        attempt_index=index,
        parent_invocation_id=target["invocation_id"],
        attempt_kind=KIND,
        operation_kind="role",
        authorization=dict(
            kind=AUTHORIZATION,
            actor_id=str(journal.repo.actor_id),
            target_invocation_id=str(target["invocation_id"]),
            failure_event_ref=RuntimeRef(
                record_kind="tool_execution", record_id=failure["record_id"]
            ).model_dump(mode="json"),
            evidence_projection=EVIDENCE_VERSION,
            maximum_new_attempts=1,
        ),
    )


def replace_previous_evidence(body, old_view, new_view):
    """Swap only the evidence list; every other byte of the commission stays as it was sent."""
    import json

    from podgen.runtime.editorial.validation import load_unique_json

    def encode(value):
        return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))

    changed = 0
    for item in body["input"]:
        if item.get("role") != "user":
            continue
        for part in item["content"]:
            value = load_unique_json(part["text"])
            if not isinstance(value, dict) or "audit_context" not in value:
                continue
            if encode(value) != part["text"]:
                raise Conflict("recheck_evidence_retry_request_encoding")
            sent = value["audit_context"]
            if sent.get("previous_evidence") != old_view["previous_evidence"]:
                raise Conflict("recheck_evidence_retry_request_mismatch")
            sent["previous_evidence"] = deepcopy(new_view["previous_evidence"])
            comparable = {k: v for k, v in sent.items() if k != "packet_evidence_index"}
            if comparable != new_view:
                raise Conflict("recheck_evidence_retry_request_mismatch")
            part["text"] = encode(value)
            changed += 1
    if changed != 1:
        raise Conflict("recheck_evidence_retry_request_mismatch")
