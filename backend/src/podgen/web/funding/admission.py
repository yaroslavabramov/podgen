"""The immutable customer offer and its queue admission share the caller's transaction."""

from bisect import bisect_left
from decimal import Decimal
from uuid import uuid4

from podgen.domain.canonical import digest
from podgen.domain.errors import Conflict, ContractError
from podgen.persistence.database import json_text, one, query

from . import continuation, ledger, receipts
from .policy import Quote
from .purchases import repair_terms


def validate_terms(policy, terms):
    if policy is None:
        raise ContractError("hosted_funding_disabled")
    if any(
        Decimal(value) > Decimal(getattr(policy.limits, field)) for field, value in terms["costs"].items()
    ):
        raise ContractError("funding_limit_exceeded")
    for action, required in terms["actions"].items():
        if action not in policy.variable_costs or action not in policy.limits.max_dispatches:
            raise ContractError("provider_risk_not_authorized")
        if Decimal(terms["reservations"].get(action, "0")) > Decimal(policy.variable_costs[action]):
            raise ContractError("provider_risk_allowance_exceeded")
        if required and required > policy.limits.max_dispatches[action]:
            raise ContractError("provider_allowance_exceeded")


def repair_limit(policy, config):
    """Monotone per-purchase limits. Reuse quote validation without looking up a wallet."""
    if not policy or not config.settings.audio_verification:
        return 0

    def exceeds_limit(units):
        try:
            validate_terms(policy, repair_terms(config, units))
        except ContractError:
            return True
        return False

    maximum = policy.limits.max_repair_candidates
    if not exceeds_limit(maximum):
        return maximum
    # Count the valid prefix. The configured ceiling is at most 50 findings.
    return bisect_left(range(1, maximum), True, key=exceeds_limit)


def _terms(policy, purchase, prior):
    terms = dict(purchase.terms, costs=dict(purchase.terms["costs"]))
    if purchase.operation == "continue_budget" and (
        not prior or not continuation.remaining(policy, prior["dispatch_counts"])
    ):
        raise ContractError("episode_continuation_unavailable")
    if prior:
        if prior["configuration"] != terms["configuration"] or prior["units"] != purchase.units:
            raise Conflict("purchase_target_changed")
        if prior["state"] == "captured":
            raise Conflict("purchase_already_delivered")
        if purchase.service == "episode":
            field = "max_writing_total_usd"
            terms["costs"][field] = max(terms["costs"][field], prior["costs"][field], key=Decimal)
    elif purchase.service == "episode" and "audio_recognition" not in terms["actions"]:
        # A legacy preparation can outlive its preset. Only existing purchases
        # can continue under their original unverified configuration.
        raise ContractError("hosted_audio_verification_required")
    validate_terms(policy, terms)
    terms["dispatches"] = {k: v or policy.limits.max_dispatches[k] for k, v in terms["actions"].items()}
    if purchase.service == "preview" and prior and prior["dispatch_counts"].get("audio_submit"):
        # The one allowed synthesis follows completed writing. A resumed
        # preview may only finish processing the existing recording.
        terms["dispatches"] = {}
    # A declined purchase needs another dispatch before taking a fresh hold.
    # Interrupted work with an existing hold can still adopt its saved receipt.
    if (
        terms.get("retry_recognition")
        and prior
        and prior["state"] == "released"
        and prior["dispatch_counts"].get("audio_recognition", 0) >= terms["dispatches"]["audio_recognition"]
    ):
        raise ContractError("provider_allowance_exceeded")
    terms["reservations"] = {
        k: terms["reservations"].get(k, policy.variable_costs[k]) for k in terms["actions"]
    }
    return terms


def prepare(tx, policy, purchase, *, reserve=False):
    if not purchase.initiator_id or not purchase.grant_revision:
        raise ContractError("funding_requires_spend_grant")
    if not policy:
        raise ContractError("hosted_funding_disabled")
    purchase.check_profiles(tx)
    wallet = ledger.account(tx, purchase.project_id, lock=reserve)
    prior = one(
        tx,
        """
        SELECT w.state,w.tariff_version,w.units,w.unit_credits,w.current_admission,w.dispatch_counts,
            a.terms->>'configuration' AS configuration, a.terms->'costs' AS costs
        FROM web_purchases w JOIN web_spend_admissions a
            ON a.project_id=w.project_id AND a.admission_id=w.current_admission
        WHERE w.project_id=:p AND w.purchase_key=:key"""
        + (" FOR UPDATE OF w" if reserve else ""),
        p=purchase.project_id,
        key=purchase.key,
    )
    if prior and purchase.service == "preview":
        local_only = prior["state"] == "held" and prior["dispatch_counts"].get("audio_submit") == 1
        if not receipts.preview_recoverable(tx, purchase.project_id, purchase.key, local_only=local_only):
            raise Conflict("preview_charge_unresolved")
    terms = _terms(policy, purchase, prior)
    price = {
        "episode": policy.tariff.episode_credits_per_minute,
        "preview": policy.tariff.preview_credits,
        "repair": policy.tariff.repair_credits_per_candidate,
    }[purchase.service]
    version = policy.tariff.version
    if prior:
        price, version = prior["unit_credits"], prior["tariff_version"]
    total = price * purchase.units
    held = total if prior and prior["state"] == "held" else 0
    offer = dict(
        operation=purchase.operation,
        tariff_version=version,
        units=purchase.units,
        unit_credits=price,
        total_credits=total,
        already_held_credits=held,
        additional_hold_credits=total - held,
    )
    fingerprint = digest(
        dict(
            contract="workspace-quote/1",
            project=str(purchase.project_id),
            initiator=str(purchase.initiator_id),
            grant=purchase.grant_revision,
            job=str(purchase.job_id),
            purchase=purchase.key,
            request=purchase.request_hash,
            previous=str(prior["current_admission"]) if prior else None,
            offer=offer,
            terms=terms,
        )
    )
    quote = Quote(**offer, quote_hash=fingerprint, available_credits=wallet["balance"] - wallet["held"])
    return quote.model_dump(), terms, wallet


def reserve(tx, policy, purchase, quote_hash):
    quote, terms, wallet = prepare(tx, policy, purchase, reserve=True)
    if quote_hash != quote["quote_hash"]:
        raise Conflict("funding_quote_changed")
    if quote["additional_hold_credits"] > quote["available_credits"]:
        raise Conflict("insufficient_available_credits")
    if wallet["admissions"] >= policy.limits.max_commands_per_workspace_day:
        raise Conflict("workspace_daily_admission_limit")
    admission = uuid4()
    project = purchase.project_id
    query(
        tx,
        """UPDATE web_credit_accounts SET admission_day=(statement_timestamp() AT TIME ZONE 'UTC')::date,
        admissions=:count WHERE project_id=:p""",
        p=project,
        count=wallet["admissions"] + 1,
    )
    query(
        tx,
        """INSERT INTO web_purchases
        (project_id,purchase_key,target_id,service,tariff_version,units,unit_credits,state,current_admission)
        VALUES (:p,:key,:target,:service,:version,:units,:price,'held',:id)
        ON CONFLICT(project_id,purchase_key) DO UPDATE SET state='held',current_admission=excluded.current_admission""",
        p=project,
        key=purchase.key,
        target=purchase.target_id,
        service=purchase.service,
        version=quote["tariff_version"],
        units=purchase.units,
        price=quote["unit_credits"],
        id=admission,
    )
    query(
        tx,
        """INSERT INTO web_spend_admissions
        (project_id,admission_id,purchase_key,initiator_id,grant_revision,operation,job_id,request_hash,quote,terms)
        VALUES (:p,:id,:key,:initiator,:grant,:operation,:job,:request,CAST(:quote AS jsonb),CAST(:terms AS jsonb))""",
        p=project,
        id=admission,
        key=purchase.key,
        initiator=purchase.initiator_id,
        grant=purchase.grant_revision,
        operation=purchase.operation,
        job=purchase.job_id,
        request=purchase.request_hash,
        quote=json_text(quote),
        terms=json_text(terms),
    )
    ledger.hold(tx, project, admission, quote["additional_hold_credits"])
    return admission


def replay(tx, job, *, initiator_id, grant_revision, request_hash, quote_hash):
    saved = one(
        tx,
        """SELECT quote FROM web_spend_admissions
        WHERE project_id=:p AND admission_id=:id AND initiator_id=:initiator AND grant_revision=:grant
        AND request_hash=:request AND job_id=:job AND operation=:operation""",
        p=job["project_id"],
        id=job["admission_id"],
        initiator=initiator_id,
        grant=grant_revision,
        request=request_hash,
        job=job.get("command_id") or job.get("audition_id"),
        operation=job.get("operation", "preview"),
    )
    if not saved or quote_hash is not None and saved["quote"]["quote_hash"] != quote_hash:
        raise Conflict("funding_admission_changed")
    return saved["quote"]
