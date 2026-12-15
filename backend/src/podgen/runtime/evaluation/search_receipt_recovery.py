"""Complete a partial /2 receipt using only a saved, terminal provider answer."""

from podgen.domain.contracts.common import BlobRef, RuntimeRef
from podgen.domain.errors import ContractError
from podgen.domain.technical_recovery_policy import VERSION
from podgen.runtime.models import web_search
from podgen.runtime.models.response_content import output_text

from . import model_turns
from .validation import load_unique_json


def reconcile(journal, root, guard):
    if root["status"] != "validation_failed" or root["operation_kind"] != "role":
        return None
    contract = journal.manifest(root["run_id"]).get("source_tool_contract") or {}
    if contract.get(web_search.KEY) != web_search.PARTIAL:
        return None
    events = journal.events(root)
    if (
        not events
        or events[-1]["event_kind"] != "failure"
        or any(e["event_kind"] in ("output_validation_error", "source_tools_final_response") for e in events)
    ):
        return None

    def reference(event):
        return RuntimeRef(record_kind="tool_execution", record_id=event["record_id"])

    failure = journal.read(reference(events[-1]))["data"].get("code")
    if failure != "provider_web_search_incomplete_or_invalid":
        return None
    turns = model_turns.rows(journal, root)
    if not turns or any(t["status"] != "response_completed" for t in turns[:-1]):
        return None
    last = turns[-1]
    if last["status"] not in ("validation_failed", "response_completed") or not last["provider_response_id"]:
        return None
    saved = next((e for e in reversed(events) if e["event_kind"] == "provider_response"), None)
    if not saved:
        return None
    ref = reference(saved)
    record = journal.read(ref)
    response = load_unique_json(journal.read_blob(ref, BlobRef.model_validate(record["response_blob"])))
    if (
        response.get("id") != last["provider_response_id"]
        or response.get("status") != "completed"
        or record["data"].get("source_turn_index") != last["turn_index"]
    ):
        return None
    try:
        output_text(response, web_search=True)
    except ContractError:
        return None
    rows, error = web_search.outcomes(response, web_search.CURRENT)
    missing = [r for r in rows if r["status"] == "completed" and r["action"] is None]
    if error or not missing:
        return None
    supplement = dict(
        web_search.receipt(web_search.CURRENT, response["id"], last["turn_index"], missing),
        supplements=web_search.PARTIAL,
    )
    known = [r for r in rows if r["status"] != "completed" or r["action"] is not None]
    if known:
        if len(events) < 2 or events[-2]["event_kind"] != "source_web_search":
            return None
        prior = journal.read(reference(events[-2]))["data"]
        if prior != web_search.receipt(web_search.PARTIAL, response["id"], last["turn_index"], known):
            return None
    guard()
    phase = journal.publication(root)
    phase.event("source_web_search", data=supplement)
    phase.event(
        "technical_reconciliation_completed",
        data=dict(
            policy=VERSION,
            previous_status=root["status"],
            origin="archived_web_search_receipt",
            provider_response_id=response["id"],
            provider_response_ref=ref.model_dump(mode="json"),
            turn_index=last["turn_index"],
        ),
    )
    phase.transition("tool_running")
    return dict(phase.commit(), status="tool_running")
