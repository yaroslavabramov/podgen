"""A bounded operational head; full HTTP history belongs only to archive/export."""

from podgen.domain.errors import ContractError

from .projection import empty
from .provider import snapshot
from .receipt import read_body


def head(journal):
    saved = journal.head()
    if saved is not None:
        return saved
    if journal.get("manifest") is None:
        return empty()
    # A prepared request and its cursor commit together. Losing the cursor
    # cannot turn an existing commission into permission for a new POST.
    raise ContractError("hosted_research_head_missing")


def latest(journal, *, projection=None):
    saved = head(journal) if projection is None else projection
    if saved.get("integrity_error"):
        raise ContractError(saved["integrity_error"])
    current = saved["current"]
    if current is None:
        return None
    if current["status"] == "completed":
        key = current["key"]
        receipt = journal.get(key + ":receipt")
        return key, snapshot(read_body(journal, key, receipt))
    return current["key"], {k: v for k, v in current.items() if k != "key"}


def status(journal, *, projection=None):
    saved = head(journal) if projection is None else projection
    records = journal.get_many(("result", "approval"))
    return describe(journal, saved, approved="approval" in records, result=records.get("result"))


def describe(journal, saved, *, approved, result=None):
    current = saved["current"]
    value = dict(
        run_id=str(journal.run_id),
        approved=approved,
        submissions=saved["submissions"],
        provider_job_id=current["id"] if current else None,
        usage=current.get("usage") if current else None,
        cost_usd=None,
        cost_basis="provider_invoice_not_available",
    )
    if saved.get("integrity_error"):
        value.update(state="needs_attention", operation_error=saved["integrity_error"])
    elif result:
        value.update(state="completed", result_ref=journal.ref("result").model_dump(mode="json"))
        if result.get("cost_usd") is not None or result.get("cost_basis") == "exa_receipts_incomplete":
            # Preserve partial receipts even if an exchange has no invoice.
            value.update(cost_usd=result["cost_usd"], cost_basis=result["cost_basis"], usage=result["usage"])
    elif current:
        value["state"] = (
            "result_processing_required" if current["status"] == "completed" else current["status"]
        )
        last = saved["last_exchange"]
        # A valid poll always advances the snapshot key, even when the job
        # stays in progress. Preserve the last good ID for an explicit retry.
        if (
            last["operation"] == "get"
            and last["receipt"]
            and last["complete"]
            and not last["error"]
            and last["status_code"] is not None
            and last["status_code"] < 300
            and last["key"] != current["key"]
        ):
            value["operation_error"] = "invalid_poll_response"
    elif saved["submissions"]:
        value["state"] = "provider_rejected" if saved["submit_rejected"] else "outcome_unknown"
    else:
        value["state"] = "prepared"
    return value
