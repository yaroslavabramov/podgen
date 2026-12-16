"""Offline review of one sale. Resolve native charges without resubmitting a provider request."""

from decimal import Decimal
from uuid import uuid5

from podgen.domain.errors import Conflict, ContractError
from podgen.persistence.database import json_text, one, query

from ..identity.audit import check_operator
from . import ledger, receipts
from .execution import delivered


def usage(tx, project, job, *, preview=False, offset=0):
    """Identify the current admission and list up to 100 physical submissions."""
    if not 0 <= offset < 2**63:
        raise ContractError("invalid_usage_offset")
    table, key = ("web_auditions", "audition_id") if preview else ("web_commands", "command_id")
    purchase = one(
        tx,
        f"""
        SELECT p.purchase_key,p.service,p.state,p.current_admission,a.job_id
        FROM {table} j JOIN web_spend_admissions original USING(project_id,admission_id)
        JOIN web_purchases p USING(project_id,purchase_key)
        JOIN web_spend_admissions a ON a.project_id=p.project_id AND a.admission_id=p.current_admission
        WHERE j.project_id=:p AND j.{key}=:job""",
        p=project,
        job=job,
    )
    if not purchase:
        raise Conflict("funding_admission_missing")
    rows = list(
        query(
            tx,
            """SELECT d.action,d.physical_id,d.outcome,d.reserved_usd,d.amount_usd,d.evidence_id
        FROM web_spend_admissions a JOIN web_provider_dispatches d USING(project_id,admission_id)
        WHERE a.project_id=:p AND a.purchase_key=:key
        ORDER BY d.action,d.physical_id LIMIT 101 OFFSET :start""",
            p=project,
            key=purchase["purchase_key"],
            start=offset,
        ).mappings()
    )
    return dict(
        purchase,
        dispatches=[dict(r) for r in rows[:100]],
        next_offset=offset + 100 if len(rows) > 100 else None,
    )


def _closed_job(tx, project, admission):
    # Follow worker lock order. Never release a live hold or an older authorization after a resume.
    link = one(
        tx,
        """SELECT operation,job_id FROM web_spend_admissions
        WHERE project_id=:p AND admission_id=:id""",
        p=project,
        id=admission,
    )
    if not link:
        raise Conflict("funding_admission_missing")
    table, key = (
        ("web_auditions", "audition_id") if link["operation"] == "preview" else ("web_commands", "command_id")
    )
    job = one(
        tx,
        f"""SELECT status FROM {table} WHERE project_id=:p AND {key}=:job
        AND admission_id=:id FOR UPDATE""",
        p=project,
        id=admission,
        job=link["job_id"],
    )
    if not job or job["status"] in ("queued", "running"):
        raise Conflict("funding_requires_terminal_job")
    ledger.account(tx, project, lock=True)
    purchase = one(
        tx,
        """SELECT p.*,a.terms FROM web_spend_admissions a
        JOIN web_purchases p USING(project_id,purchase_key)
        WHERE a.project_id=:p AND a.admission_id=:id AND p.current_admission=a.admission_id
        FOR UPDATE OF p""",
        p=project,
        id=admission,
    )
    if not purchase:
        raise Conflict("funding_admission_changed")
    return purchase, delivered(tx, purchase)


def reconcile(tx, project, admission):
    """Close the crash window between a durable delivery and worker settlement."""
    purchase, complete = _closed_job(tx, project, admission)
    pending = receipts.reconcile(tx, project, purchase["purchase_key"])
    state = purchase["state"]
    if state == "held" and complete:
        ledger.settle(tx, project, purchase, capture=True)
        state = "captured"
    return dict(state=state, unresolved_supplier_costs=pending.unpriced)


def release(tx, project, admission, operation_id, *, operator, reason):
    check_operator(operator, reason)

    def previous():
        return one(
            tx,
            """SELECT * FROM web_credit_entries
            WHERE project_id=:p AND operation_id=:op""",
            p=project,
            op=operation_id,
        )

    entry = previous()
    if not entry:
        purchase, complete = _closed_job(tx, project, admission)
        entry = previous()
    if entry:
        if (entry["kind"], entry["admission_id"], entry["operator_name"], entry["reason"]) != (
            "release",
            admission,
            operator,
            reason,
        ):
            raise Conflict("credit_operation_reused_with_different_input")
        return dict(entry)
    if complete or purchase["state"] != "held":
        raise Conflict("credit_release_not_permitted")
    if receipts.reconcile(tx, project, purchase["purchase_key"]).uncertain:
        raise Conflict("provider_charges_unresolved")
    return ledger.settle(
        tx, project, purchase, capture=False, operator=operator, reason=reason, operation_id=operation_id
    )


def confirm(tx, project, admission, operation_id, *, operator, reason, action, physical_id, usd: Decimal):
    """A trusted invoice can resolve a missing charge. Keep the native evidence intact."""
    check_operator(operator, reason)
    if not usd.is_finite() or not 0 <= usd < 10**15 or usd != usd.quantize(Decimal("0.000000001")):
        raise ContractError("invalid_supplier_amount")
    event_id = uuid5(project, "supplier-invoice:" + str(operation_id))
    details = dict(
        operation_id=str(operation_id),
        action=action,
        physical_id=physical_id,
        amount_usd=format(usd, ".9f"),
        reason=reason,
    )
    ledger.account(tx, project, lock=True)
    previous = one(
        tx,
        """SELECT event_type,operator_name,subject_id,details->'confirmation' AS confirmation FROM web_security_events
        WHERE project_id=:p AND event_id=:id""",
        p=project,
        id=event_id,
    )
    if previous:
        if (
            previous["event_type"],
            previous["operator_name"],
            previous["subject_id"],
            previous["confirmation"],
        ) != ("supplier_invoice", operator, admission, details):
            raise Conflict("credit_operation_reused_with_different_input")
        return details
    changed = one(
        tx,
        """WITH prior AS (
            SELECT d.outcome,d.amount_usd::text AS amount_usd
            FROM web_provider_dispatches d JOIN web_spend_admissions a USING(project_id,admission_id)
            JOIN web_purchases p USING(project_id,purchase_key)
            WHERE d.project_id=:p AND p.current_admission=:id AND d.action=:action
                AND d.physical_id=:physical AND d.outcome NOT IN ('confirmed','reserved') FOR UPDATE OF d
        ) UPDATE web_provider_dispatches d SET amount_usd=:amount,outcome='confirmed'
        FROM prior WHERE d.project_id=:p AND d.action=:action AND d.physical_id=:physical
        RETURNING prior.*""",
        p=project,
        id=admission,
        amount=usd,
        action=action,
        physical=physical_id,
    )
    if not changed:
        raise Conflict("supplier_charge_not_confirmable")
    query(
        tx,
        """INSERT INTO web_security_events(event_id,project_id,operator_name,event_type,subject_id,details)
        VALUES(:event,:p,:name,'supplier_invoice',:id,CAST(:details AS jsonb))""",
        event=event_id,
        p=project,
        name=operator,
        id=admission,
        details=json_text(dict(confirmation=details, previous=dict(changed))),
    )
    return details
