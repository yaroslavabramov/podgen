"""Target a proven unsent physical turn while retaining the paid conversation and read receipts."""

from podgen.domain.errors import Conflict

from . import model_turns
from .input_budget_recovery import turn_input_policy as turn_input_policy
from .retry import lineage as lineage


def continuation(journal, root):
    return resume_lineage(journal, lineage(journal, root))


def resume_lineage(journal, ancestors, *, receipt_metadata=None):
    """Carry only the previous model turn and the source results needed by the new request."""
    if len(ancestors) == 1:
        return 0, []
    parent, current = ancestors[-2:]
    auth = journal.request_record(current)["authorization"]
    resume = auth.get("source_tool_resume") or {}
    if resume.get("source_root_invocation_id") != str(parent["invocation_id"]):
        raise Conflict("source_tool_resume_authorization_mismatch")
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
    return resume["turn_index"], records
