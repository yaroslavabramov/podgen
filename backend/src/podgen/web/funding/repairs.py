"""Quote a repair against its exact master, native attempts and remaining allowances."""

from dataclasses import replace
from decimal import Decimal

from podgen.domain.errors import Conflict
from podgen.episodes.production.recognition import verified_render_id
from podgen.episodes.production.repair_delivery import VERSION
from podgen.episodes.production.repair_targets import proposal_id
from podgen.persistence.database import query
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


def _history(tx, purchase, targets):
    """Seek the first dispatch of each finding, then the orders which actually used it."""
    render = verified_render_id(purchase.target_id)
    first = [f"{render}:{prefix(target)}:attempt:1" for target in targets]
    return list(
        query(
            tx,
            """
            WITH orders AS MATERIALIZED (
                SELECT DISTINCT a.purchase_key
                FROM web_provider_dispatches d JOIN web_spend_admissions a USING(project_id,admission_id)
                WHERE d.project_id=:p AND d.action='audio_replacement'
                    AND d.physical_id=ANY(CAST(:first AS text[]))
            )
            SELECT a.purchase_key,a.terms->'repair_delivery'->>'version' AS version,
                d.action,d.physical_id
            FROM orders o JOIN web_spend_admissions a USING(purchase_key)
            JOIN web_provider_dispatches d USING(project_id,admission_id)
            WHERE a.project_id=:p""",
            p=purchase.project_id,
            first=first,
        ).mappings()
    )


def resolve(tx, purchase, progress, payload):
    """Grant one additional physical delivery for each confirmed first refusal.

    A changed batch cannot pay again for a finding already in another order.
    Reading native receipts also handles a crash before financial settlement.
    """
    targets = _targets(purchase, progress)
    history = _history(tx, purchase, targets)
    key = purchase.key
    if any(row["purchase_key"] != key for row in history):
        raise Conflict("repair_requires_original_selection")
    issued = {row["physical_id"]: references(row["action"], row["physical_id"])["receipt"] for row in history}
    facts = runtime_facts(tx, purchase.project_id, issued.values())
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
        root, _, attempt = physical.rpartition(":attempt:")
        if attempt != "1" or row["version"] != VERSION:
            raise Conflict("episode_repair_retry_exhausted")
        action = row["action"]
        # Even a completed retry consumes its original risk allowance.
        actions[action] += 1
        exposure += Decimal(terms["reservations"][action])
        if root + ":attempt:2" not in issued:
            # Both stages use <render>:local-replacement:<proposal>:...
            target = root.split(":", 3)[2]
            if target not in targets:
                raise Conflict("repair_requires_original_selection")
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
    render, _, rest = identity.partition(":")
    kind, _, rest = rest.partition(":")
    target, _, step = rest.partition(":")
    if (
        delivery.get("version") != VERSION
        or render != str(verified_render_id(run_id))
        or kind != "local-replacement"
        or target not in delivery["targets"]
    ):
        raise FundingDenied("repair_dispatch_not_authorized")
    if action == "audio_localization":
        segment, _, rest = step.partition(":")
        digest, _, step = rest.partition(":")
        if segment != "localization" or not digest:
            raise FundingDenied("repair_dispatch_not_authorized")
    if step != "attempt:1" and (step != "attempt:2" or delivery["targets"][target] != action):
        raise FundingDenied("repair_dispatch_not_authorized")
