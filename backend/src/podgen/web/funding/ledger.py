"""One workspace lock serializes balance changes and new admissions."""

from uuid import UUID, uuid5

from podgen.domain.errors import Conflict, ContractError
from podgen.persistence.database import one, query

from .policy import Balance

MAX_CREDITS = 2**53 - 1


def account(tx, project_id, *, lock=False):
    suffix = " FOR UPDATE" if lock else ""
    wallet = one(
        tx,
        """
        SELECT balance,held,CASE WHEN admission_day=(statement_timestamp() AT TIME ZONE 'UTC')::date
            THEN admissions ELSE 0 END AS admissions
        FROM web_credit_accounts WHERE project_id=:p"""
        + suffix,
        p=project_id,
    )
    if wallet is None and lock:
        raise Conflict("insufficient_available_credits")
    return wallet or dict(balance=0, held=0, admissions=0)


def balance(tx, project_id, before=None):
    wallet = account(tx, project_id)
    entries = list(
        query(
            tx,
            """
        SELECT sequence,operation_id,kind,balance_delta,held_delta,created_at FROM web_credit_entries
        WHERE project_id=:p AND sequence<:b ORDER BY sequence DESC LIMIT 51""",
            p=project_id,
            b=before if before is not None else 2**63 - 1,
        ).mappings()
    )
    return Balance(
        total_credits=wallet["balance"],
        held_credits=wallet["held"],
        available_credits=wallet["balance"] - wallet["held"],
        entries=entries[:50],
        next_before=entries[49]["sequence"] if len(entries) > 50 else None,
    ).model_dump(mode="json")


def post(
    tx, project_id, operation_id, kind, delta, held, reason, *, operator=None, admission=None, reverses=None
):
    """Caller owns the account lock. Both deltas and the immutable row must commit together."""
    result = one(
        tx,
        """
        WITH changed AS (
          UPDATE web_credit_accounts SET balance=balance+:delta, held=held+:held
          WHERE project_id=:p AND balance+:delta BETWEEN held+:held AND :maximum AND held+:held>=0
          RETURNING project_id
        )
        INSERT INTO web_credit_entries(project_id,operation_id,kind,balance_delta,held_delta,
                                       admission_id,operator_name,reason,reverses)
        SELECT project_id,:id,:kind,:delta,:held,:admission,:operator,:reason,:reverses FROM changed
        RETURNING *""",
        p=project_id,
        id=operation_id,
        kind=kind,
        delta=delta,
        held=held,
        admission=admission,
        operator=operator,
        reason=reason,
        reverses=reverses,
        maximum=MAX_CREDITS,
    )
    if not result:
        raise Conflict(
            "insufficient_available_credits" if delta < 0 or held > 0 else "credit_balance_out_of_range"
        )
    return dict(result)


def hold(tx, project_id, admission, amount):
    if amount:
        post(
            tx,
            project_id,
            uuid5(admission, "hold"),
            "hold",
            0,
            amount,
            "Reserve quoted credits",
            admission=admission,
        )


def settle(tx, project_id, purchase, *, capture, operator=None, reason=None, operation_id=None):
    """Native delivery proof or an audited operator resolution is required."""
    admission = purchase["current_admission"]
    amount = purchase["units"] * purchase["unit_credits"]
    kind, state = ("capture", "captured") if capture else ("release", "released")
    if purchase["state"] == state:
        return
    if purchase["state"] != "held":
        raise Conflict("credit_purchase_already_closed")
    query(
        tx,
        """
        UPDATE web_purchases SET state=:state WHERE project_id=:p AND purchase_key=:key""",
        state=state,
        p=project_id,
        key=purchase["purchase_key"],
    )
    return post(
        tx,
        project_id,
        operation_id or uuid5(admission, kind),
        kind,
        -amount if capture else 0,
        -amount,
        reason or ("Delivery completed" if capture else "Delivery cancelled or failed"),
        admission=admission,
        operator=operator,
    )


def audit_fields(operator, reason):
    if not operator.strip() or not reason.strip() or len(operator) > 200 or len(reason) > 1000:
        raise ContractError("credit_adjustment_requires_operator_and_reason")


def adjust(tx, project_id, operation_id, kind, *, operator, reason, credits=None, reverses=None):
    """Offline treasury actions. A refund always names one original capture."""
    audit_fields(operator, reason)
    if kind == "refund":
        if credits is not None or not reverses:
            raise ContractError("refund_requires_original_capture")
        reverses = UUID(str(reverses))
    elif (
        kind not in ("credit", "debit")
        or type(credits) is not int
        or not 0 < credits <= MAX_CREDITS
        or reverses
    ):
        raise ContractError("invalid_credit_adjustment")
    if kind == "credit":
        existing = one(
            tx,
            """INSERT INTO web_credit_accounts(project_id)
            SELECT project_id FROM web_workspaces WHERE project_id=:p ON CONFLICT DO NOTHING RETURNING 1""",
            p=project_id,
        )
        if not existing and not one(tx, "SELECT 1 FROM web_workspaces WHERE project_id=:p", p=project_id):
            raise Conflict("workspace_not_found")
    account(tx, project_id, lock=True)
    if kind == "refund":
        capture = one(
            tx,
            """
            SELECT -balance_delta AS amount FROM web_credit_entries
            WHERE project_id=:p AND operation_id=:id AND kind='capture'""",
            p=project_id,
            id=reverses,
        )
        if not capture:
            raise Conflict("credit_capture_not_found")
        credits = capture["amount"]
    delta = -credits if kind == "debit" else credits
    previous = one(
        tx,
        """
        SELECT * FROM web_credit_entries WHERE project_id=:p AND operation_id=:id""",
        p=project_id,
        id=operation_id,
    )
    if previous:
        if (
            previous["kind"],
            previous["balance_delta"],
            previous["operator_name"],
            previous["reason"],
            previous["reverses"],
        ) != (kind, delta, operator, reason, reverses):
            raise Conflict("credit_operation_reused_with_different_input")
        return dict(previous)
    if reverses and one(
        tx, "SELECT 1 FROM web_credit_entries WHERE project_id=:p AND reverses=:id", p=project_id, id=reverses
    ):
        raise Conflict("credit_capture_already_refunded")
    return post(tx, project_id, operation_id, kind, delta, 0, reason, operator=operator, reverses=reverses)
