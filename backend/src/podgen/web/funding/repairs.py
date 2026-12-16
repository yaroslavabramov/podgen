"""Quote a repair against its exact master, native attempts and remaining allowances."""

from dataclasses import replace
from decimal import Decimal

from podgen.domain.errors import Conflict
from podgen.episodes.production.recognition import verified_render_id
from podgen.episodes.production.repair_delivery import VERSION
from podgen.episodes.production.repair_targets import proposal_id
from podgen.persistence.database import query
from podgen.runtime.evaluation.audio.journal import record_id as audio_id
from podgen.runtime.evaluation.audio.local_replacement.attempts import receipt_state
from podgen.runtime.evaluation.audio.local_replacement.contracts import prefix

from .policy import FundingDenied
from .receipts import references, runtime_facts


def _targets(purchase, progress):
    audit = progress["audio_verification"]
    master = progress.get("audio_master") or audit["master"]
    return {
        str(proposal_id(purchase.target_id, audit, master, candidate)): None
        for candidate in purchase.terms["repair"]["candidates"]
    }


def _history(tx, purchase):
    """After any dispatch the entire quoted selection belongs to that order."""
    binding = purchase.terms["repair"]
    return list(
        query(
            tx,
            """
            WITH orders AS MATERIALIZED (
                SELECT a.project_id,a.purchase_key
                FROM web_spend_admissions a JOIN web_purchases w USING(project_id,purchase_key)
                WHERE a.project_id=:p AND a.operation='repair' AND w.target_id=:run
                  AND a.admission_id=w.current_admission
                  AND a.terms#>>'{repair,master}'=:master
                  AND (a.terms#>'{repair,candidates}') ?| CAST(:candidates AS text[])
            )
            SELECT a.purchase_key,a.terms->'repair_delivery'->>'version' AS version,
                d.action,d.physical_id
            FROM orders o JOIN web_spend_admissions a USING(project_id,purchase_key)
            JOIN web_provider_dispatches d USING(project_id,admission_id)
            WHERE a.project_id=:p""",
            p=purchase.project_id,
            run=purchase.target_id,
            master=binding["master"],
            candidates=binding["candidates"],
        ).mappings()
    )


def _attempt(render, action, identity):
    """Read the same native dispatch identity at approval and recovery."""
    token, _, rest = identity.partition(":")
    kind, _, rest = rest.partition(":")
    target, _, step = rest.partition(":")
    if token != str(render) or kind != "local-replacement":
        return None, None
    if action == "audio_localization":
        segment, _, rest = step.partition(":")
        digest, _, step = rest.partition(":")
        if segment != "localization" or not digest:
            return None, None
    elif action != "audio_replacement":
        return None, None
    return target, step


def resolve(tx, purchase, progress, payload):
    """Grant one additional physical delivery for each confirmed first refusal.

    A changed batch cannot pay again for a finding already in another order.
    Reading native receipts also handles a crash before financial settlement.
    """
    targets = _targets(purchase, progress)
    history = _history(tx, purchase)
    key = purchase.key
    if any(row["purchase_key"] != key for row in history):
        raise Conflict("repair_requires_original_selection")
    issued = {row["physical_id"]: references(row["action"], row["physical_id"])["receipt"] for row in history}
    render = verified_render_id(purchase.target_id)
    approvals = {target: audio_id(render, prefix(target) + ":approval") for target in targets}
    facts = runtime_facts(tx, purchase.project_id, [*issued.values(), *approvals.values()]) if issued else {}
    terms = purchase.terms
    actions = dict(terms["actions"])
    exposure = Decimal(terms["costs"]["max_repair_usd"])
    for row in history:
        physical = row["physical_id"]
        state = receipt_state(facts.get(issued[physical]))
        if state == "outcome_unknown":
            raise Conflict("episode_repair_outcome_unknown")
        if state != "provider_rejected":
            continue
        action = row["action"]
        target, step = _attempt(render, action, physical)
        if target not in targets:
            raise Conflict("repair_requires_original_selection")
        # A newer admission may have resumed a pre-upgrade, one-delivery approval.
        approval = facts.get(approvals[target], {})
        limit = approval.get("localization_limit" if action == "audio_localization" else "replacement_limit")
        if step != "attempt:1" or row["version"] != VERSION or limit != 2:
            raise Conflict("episode_repair_retry_exhausted")
        # Even a completed retry consumes its original risk allowance.
        actions[action] += 1
        exposure += Decimal(terms["reservations"][action])
        if physical.removesuffix(step) + "attempt:2" not in issued:
            targets[target] = action
    retry = any(targets.values())
    if retry and not payload.get("retry_repair"):
        raise Conflict("episode_repair_retry_required")
    if payload.get("retry_repair") and not retry:
        raise Conflict("episode_repair_retry_unavailable")
    delivery = dict(version=VERSION, targets=targets)
    costs = dict(terms["costs"], max_repair_usd=str(exposure))
    terms = dict(terms, repair_delivery=delivery, actions=actions, costs=costs)
    return replace(purchase, terms=terms), dict(payload, repair_delivery=delivery)


def authorize(delivery, run_id, action, identity):
    """A multi-finding order cannot spend a sibling's allowance on a retry."""
    target, step = _attempt(verified_render_id(run_id), action, identity)
    if delivery.get("version") != VERSION or target not in delivery["targets"]:
        raise FundingDenied("repair_dispatch_not_authorized")
    if step != "attempt:1" and (step != "attempt:2" or delivery["targets"][target] != action):
        raise FundingDenied("repair_dispatch_not_authorized")
