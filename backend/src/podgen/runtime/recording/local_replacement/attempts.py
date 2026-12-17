from decimal import Decimal

from podgen.domain.errors import ContractError

from ..exchange_history import attempts, revisions
from ..fidelity.deliveries import rejected as recognition_rejected


def receipt_state(receipt):
    if receipt and receipt["complete"] and not receipt["error"]:
        code = receipt["status_code"]
        if type(code) is int and 200 <= code < 300:
            return "receipt_saved"
        if receipt.get("contract") == "audio-local-asr-receipt/1":
            return "provider_rejected" if recognition_rejected(receipt) else "outcome_unknown"
        if code in (400, 401, 403, 404, 405, 413, 415, 422, 429):
            return "provider_rejected"
    return "outcome_unknown"


def delivery_key(root, rows, retry_reason, error):
    if retry_reason is None:
        return rows[-1]["key"] if rows else root + ":attempt:1"
    # A crash between preparation and the atomic dispatch may leave an
    # unsubmitted retry. Resume that key without overwriting its audit reason.
    submitted = rows[:-1] if rows and not rows[-1]["intent"] else rows
    if (
        not retry_reason.strip()
        or not submitted
        or receipt_state(submitted[-1]["receipt"]) != "provider_rejected"
    ):
        raise ContractError(error)
    return f"{root}:attempt:{len(submitted) + 1}"


def state(journal, key):
    rows = revisions(journal, key)
    if rows and rows[-1]["result"]:
        return "synthesized"
    if rows and rows[-1]["failure"]:
        return "processing_failed"
    receipt = journal.get(key + ":receipt")
    if receipt:
        return receipt_state(receipt)
    return "outcome_unknown" if journal.get(key + ":submit") else "prepared"


def ledger(journal, key):
    count, cost = 0, Decimal(0)
    for row in attempts(journal, key):
        if row["intent"]:
            count += 1
            result = next((r["result"] for r in reversed(row["processing"]) if r["result"]), None)
            known = result["cost"].get("usd") if result else None
            cost += Decimal(known if known is not None else row["intent"]["reservation_usd"])
    return count, cost
