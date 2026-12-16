"""Bounded financial projections of native receipts. No provider calls or content reads."""

from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from itertools import batched
from uuid import UUID

from podgen.domain import cost_budget
from podgen.domain.errors import ContractError
from podgen.persistence.database import json_text, query
from podgen.persistence.private_journal.contracts import operation_id
from podgen.research.hosted.journal import record_id as research_id
from podgen.research.hosted.projection import REJECTED
from podgen.runtime.evaluation.audio.attempts import prefix
from podgen.runtime.evaluation.audio.fidelity.budget import price_for_frames
from podgen.runtime.evaluation.audio.fidelity.deliveries import rejected as recognition_rejected
from podgen.runtime.evaluation.audio.journal import record_id as audio_id

from . import synthesis


@dataclass(frozen=True)
class Charge:
    outcome: str
    amount: Decimal | None
    evidence: UUID | None
    reservation: Decimal | None = None
    acknowledged: bool = False


@dataclass
class Outstanding:
    """A delivered response can be missing a price without being a lost request."""

    unpriced: bool = False
    uncertain: bool = False


def _amount(value):
    if value is None:
        return None
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.000000001"), rounding=ROUND_CEILING)
        return amount if amount.is_finite() and 0 <= amount < 10**15 else None
    except InvalidOperation:
        return None


def _receipt(amount, evidence, *, outcome="measured", reserve=None, acknowledged=False):
    amount = _amount(amount)
    return Charge(
        outcome if amount is not None else "unknown", amount, evidence, _amount(reserve), acknowledged
    )


def _models(tx, project, operations):
    """The last correction supersedes its own submission, including a late receipt."""
    if not operations:
        return {}
    rows = query(
        tx,
        """
        SELECT DISTINCT ON (c->>'operation_id') c->>'operation_id' AS op,c->'new' AS charge,
               c->>'evidence_entry_id' AS evidence
        FROM execution_entries e CROSS JOIN LATERAL jsonb_array_elements(e.charge_changes) c
        WHERE project_id=:p AND charge_operations && CAST(:ids AS uuid[])
          AND (c->>'operation_id')::uuid=ANY(CAST(:ids AS uuid[]))
        ORDER BY c->>'operation_id',e.revision DESC""",
        p=project,
        ids=list(operations),
    ).mappings()
    facts = {}
    for row in rows:
        usage = row["charge"]
        price = usage.get("cost_microusd")
        amount = Decimal(price) / 1000000 if price is not None else None
        evidence = UUID(row["evidence"])
        if usage.get("rejected_calls"):
            fact = _receipt(0, evidence, outcome="rejected")
        elif usage.get("uncertain_calls"):
            fact = _receipt(None, evidence, reserve=amount)
        else:
            fact = _receipt(amount, evidence)
        facts[UUID(row["op"])] = fact
    return facts


def references(action, identity):
    """Derive indexed native record IDs from a physical dispatch, independent of worker leases."""
    token, _, key = identity.partition(":")
    run = UUID(token)
    if action == "model_submit":
        return {"charge": operation_id(run, "submit")}
    if action == "hosted_research_submit":
        return dict(
            fee=research_id(run, "agent-fee"),
            result=research_id(run, "result"),
            receipt=research_id(run, "exchange:1:receipt"),
        )
    if action == "exa_contents":
        return dict(receipt=research_id(run, key + ":receipt"))
    if action == "line_research_submit":
        return dict(
            intent=research_id(run, key),
            result=research_id(run, key.replace(":request", ":response")),
            failure=research_id(run, key.replace(":request", ":failure")),
        )
    if action == "audio_submit":
        cell, take = key.rsplit(":", 1)
        key = prefix(cell, int(take))
    result = key + (":processing:1:result" if action == "audio_replacement" else ":result")
    ids = dict(
        intent=audio_id(run, key + ":submit"),
        receipt=audio_id(run, key + ":receipt"),
        result=audio_id(run, result),
    )
    if action == "audio_localization":
        ids["manifest"] = audio_id(run, key.rsplit(":attempt:", 1)[0] + ":manifest")
    return ids


def runtime_facts(tx, project, ids):
    if not ids:
        return {}
    rows = query(
        tx,
        """
        SELECT record_id,contract,cost_usd AS amount,usage->>'agent_usd' AS agent,
            approval->'max_requests' AS replacement_limit,
            approval#>'{localization_budget,max_requests}' AS localization_limit,
            cost->>'usd' AS estimate,outcome,reservation_usd AS reservation,complete,error,status_code,
            response->'usage' AS usage,transport_proof->>'sample_frames' AS frames,
            transport_proof->>'sample_rate_hz' AS hz,
            CASE WHEN json_typeof(response->'output')='array' THEN ARRAY(
                SELECT item->>'status' FROM json_array_elements(response->'output') item
                WHERE item->>'type'='web_search_call') END AS searches
        FROM runtime_records CROSS JOIN LATERAL json_to_record(payload) x(
            contract text, approval json, cost_usd text, usage json, cost json, outcome text, reservation_usd text,
            complete json, error json, status_code json, response json, transport_proof json)
        WHERE project_id=:p AND record_id=ANY(CAST(:ids AS uuid[]))""",
        p=project,
        ids=list(ids),
    ).mappings()
    return {row["record_id"]: row for row in rows}


def _line(records, rate):
    if failure := records.get("failure"):
        if failure["outcome"] == "rejected":
            return _receipt(0, failure["record_id"], outcome="rejected")
    result = records.get("result")
    if result and rate:
        response = dict(
            usage=result["usage"],
            output=[dict(type="web_search_call", status=status) for status in result["searches"] or ()],
        )
        try:
            price = cost_budget.charge(dict(rates={"line": rate}), "line", response)
        except ContractError:
            return _receipt(None, result["record_id"], acknowledged=True)
        return _receipt(Decimal(price) / 1000000, result["record_id"])
    return _receipt(None, failure["record_id"] if failure else None)


def _successful(receipt):
    if not receipt or not receipt["complete"] or receipt["error"]:
        return False
    status = receipt["status_code"]
    return type(status) is int and 200 <= status < 300


def preview_recoverable(tx, project, purchase_key, *, local_only):
    """A crash may leave a complete response awaiting local decoding and pricing."""
    pending = list(
        query(
            tx,
            """SELECT d.action,d.physical_id FROM web_provider_dispatches d
            JOIN web_spend_admissions a USING(project_id,admission_id)
            WHERE a.project_id=:p AND a.purchase_key=:key
              AND d.outcome IN ('unknown','reserved') LIMIT 2""",
            p=project,
            key=purchase_key,
        ).mappings()
    )
    if not pending:
        return True
    if not local_only or len(pending) != 1 or pending[0]["action"] != "audio_submit":
        return False
    record = references("audio_submit", pending[0]["physical_id"])["receipt"]
    return _successful(runtime_facts(tx, project, [record]).get(record))


def _read(action, records, row):
    result, receipt = records.get("result"), records.get("receipt")
    ok = receipt and receipt["complete"] and not receipt["error"]
    if action == "line_research_submit":
        return _line(records, row["line_rate"])
    if action == "hosted_research_submit":
        if fee := records.get("fee"):
            return _receipt(fee["amount"], fee["record_id"], acknowledged=True)
        if result:
            # Legacy Exa reports include page batches in the total. Only the agent fee belongs here.
            return _receipt(result["agent"], result["record_id"], acknowledged=True)
        if ok and receipt["status_code"] in REJECTED:
            return _receipt(0, receipt["record_id"], outcome="rejected")
    if action == "exa_contents" and ok:
        return _receipt(receipt["amount"], receipt["record_id"], acknowledged=receipt["status_code"] == 200)
    if action in ("audio_submit", "audio_replacement") and (speech := result or records.get("output")):
        return _receipt(speech["estimate"], speech["record_id"], outcome="estimated", acknowledged=True)
    intent = records.get("intent")
    reserve = intent["reservation"] if intent else None
    if intent and _successful(receipt):
        if action == "audio_recognition":
            # Shared delivery budgets reserve the exact submitted frame price.
            return _receipt(reserve, receipt["record_id"], outcome="estimated", reserve=reserve)
        if action == "audio_localization" and (manifest := records.get("manifest")):
            try:
                amount = price_for_frames(int(manifest["frames"]), int(manifest["hz"]), row["asr_rate"])
            except (ArithmeticError, ValueError, TypeError):
                amount = None
            return _receipt(
                amount, receipt["record_id"], outcome="estimated", reserve=reserve, acknowledged=True
            )
    return _receipt(
        None,
        receipt["record_id"] if receipt else None,
        reserve=reserve,
        acknowledged=recognition_rejected(receipt)
        if action in ("audio_recognition", "audio_localization")
        else bool(ok and receipt["status_code"] in REJECTED),
    )


def _batch(tx, project, batch, pending):
    ids = [references(row["action"], row["physical_id"]) for row in batch]
    models = _models(tx, project, {ref["charge"] for ref in ids if "charge" in ref})
    runtime = runtime_facts(
        tx, project, {target for ref in ids if "charge" not in ref for target in ref.values()}
    )
    missing = [
        ref["receipt"]
        for row, ref in zip(batch, ids, strict=True)
        if row["action"] in ("audio_submit", "audio_replacement")
        and ref["result"] not in runtime
        and _successful(runtime.get(ref["receipt"]))
    ]
    outputs = synthesis.outputs(tx, project, missing)
    changes = []
    for row, ref in zip(batch, ids, strict=True):
        if "charge" in ref:
            fact = models.get(ref["charge"]) or _receipt(None, None)
        else:
            records = {k: runtime[v] for k, v in ref.items() if v in runtime}
            if output := outputs.get(ref.get("receipt")):
                records["output"] = output
            fact = _read(row["action"], records, row)
        # A subsequent incomplete observation cannot erase a known charge.
        if fact.amount is None and row["amount_usd"] is not None:
            continue
        if fact.amount is None:
            pending.unpriced = True
            pending.uncertain |= not fact.acknowledged
        changes.append(
            dict(
                action=row["action"],
                physical_id=row["physical_id"],
                outcome=fact.outcome,
                amount=str(fact.amount) if fact.amount is not None else None,
                reservation=str(fact.reservation) if fact.reservation else None,
                evidence=str(fact.evidence) if fact.evidence else None,
            )
        )
    if changes:
        query(
            tx,
            """
            UPDATE web_provider_dispatches d SET outcome=c.outcome,amount_usd=c.amount,
                reserved_usd=COALESCE(c.reservation,d.reserved_usd), evidence_id=c.evidence
            FROM jsonb_to_recordset(CAST(:changes AS jsonb)) c
                (action text,physical_id text,outcome text,amount numeric,reservation numeric,evidence uuid)
            WHERE d.project_id=:p AND d.action=c.action AND d.physical_id=c.physical_id
                AND d.outcome<>'confirmed'
                AND (d.outcome,d.amount_usd,d.reserved_usd,d.evidence_id) IS DISTINCT FROM
                    (c.outcome,c.amount,COALESCE(c.reservation,d.reserved_usd),c.evidence)
        """,
            p=project,
            changes=json_text(changes),
        )


def reconcile(tx, project, purchase_key):
    """Recheck native financial facts for one order, including all its resumed commands."""
    rows = query(
        tx,
        """
        SELECT d.action,d.physical_id,d.amount_usd,a.terms->'line_rate' AS line_rate,a.terms->>'asr_rate' AS asr_rate
        FROM web_spend_admissions a JOIN web_provider_dispatches d USING(project_id,admission_id)
        WHERE a.project_id=:p AND a.purchase_key=:key AND d.outcome<>'confirmed'""",
        p=project,
        key=purchase_key,
    ).mappings()
    pending = Outstanding()
    for batch in batched(rows, 128):
        _batch(tx, project, batch, pending)
    return pending
