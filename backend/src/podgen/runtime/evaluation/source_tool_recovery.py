"""Target a proven unsent physical turn while retaining the paid conversation and read receipts."""

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict

from . import model_turns
from .input_budget_recovery import turn_input_policy as turn_input_policy
from .turn_evidence import lineage as lineage
from .turn_evidence import resume_authorization, retry_request


def continuation(journal, root, *, receipt_metadata=None):
    """Validate the explicit authorization and exact failed-turn request before any network action."""
    ancestors = lineage(journal, root)
    for parent, child in zip(ancestors, ancestors[1:], strict=False):
        record = journal.read(RuntimeRef(record_kind="tool_execution", record_id=child["request_record_id"]))
        auth = record["authorization"]
        expected = resume_authorization(journal, parent)["source_tool_resume"]
        if (
            auth.get("source_tool_resume") != expected
            or auth.get("actor_id") != str(journal.repo.actor_id)
            or auth.get("target_invocation_id") != str(parent["invocation_id"])
            or auth.get("maximum_new_attempts") != 1
        ):
            raise Conflict("source_tool_resume_authorization_mismatch")
        if child["attempt_kind"] == "credit_retry":
            from .credit_recovery import refusal_evidence

            receipt = refusal_evidence(journal, parent)
            if auth.get("kind") != "credit-refusal-retry-v1" or auth.get(
                "refusal_event_ref"
            ) != receipt.model_dump(mode="json"):
                raise Conflict("source_tool_resume_authorization_mismatch")
        elif child["attempt_kind"] == "technical_retry":
            from .technical_recovery import validate_retry

            validate_retry(journal, child, parent)
        elif child["attempt_kind"] == "total_input_retry":
            from .total_input_recovery import effective_ceiling

            effective_ceiling(journal, child["run_id"])
        else:
            from .input_budget_recovery import effective_limits

            effective_limits(journal, child)
        body, original = journal.request(child), retry_request(journal, parent)
        if {k: v for k, v in body.items() if k != "metadata"} != {
            k: v for k, v in original.items() if k != "metadata"
        }:
            raise Conflict("source_tool_resume_request_changed")
    if len(ancestors) == 1:
        return 0, []
    auth = journal.read(RuntimeRef(record_kind="tool_execution", record_id=root["request_record_id"]))[
        "authorization"
    ]
    if receipt_metadata is None:
        records = [
            record
            for ancestor in ancestors[:-1]
            for record in model_turns.events(journal, ancestor, kinds={"source_tool_result"})
        ]
    else:
        owners = {str(ancestor["invocation_id"]) for ancestor in ancestors[:-1]}
        records = [
            {"data": entry.data}
            for entry in receipt_metadata
            if entry.invocation_id in owners and entry.kind == "source_tool_result"
        ]
    records.sort(key=lambda record: record["data"]["call_index"])
    if [record["data"]["call_index"] for record in records] != list(range(len(records))):
        raise Conflict("source_tool_resume_receipts_changed")
    return auth["source_tool_resume"]["turn_index"], records
