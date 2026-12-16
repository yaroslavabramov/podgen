"""Authorize one proven unsent turn without exposing the supplier budget."""

from decimal import Decimal

from podgen.domain.cost_budget import MICRO
from podgen.domain.errors import Conflict, ContractError
from podgen.episodes.production.budget_recovery import SUMMARY
from podgen.persistence.database import one

from .purchases import purchase_key


def _limit(policy, retry):
    if not policy:
        return None
    # Writing uses whole microdollars. Never round the operator's cap upwards.
    ceiling = int(Decimal(policy.limits.max_writing_total_usd) * MICRO)
    allowance = int(Decimal(policy.variable_costs.get("model_submit", "0")) * MICRO)
    if ceiling < retry["minimum_total_microusd"] or allowance < retry["reservation_microusd"]:
        return None
    return format(ceiling / MICRO, "f")


def resolve(policy, stop, payload):
    if not stop or stop["stop_id"] != payload.get("budget_stop_id"):
        raise Conflict("episode_writing_budget_stop_changed")
    amount = _limit(policy, stop["retry_cost"])
    if not amount:
        raise ContractError("episode_continuation_unavailable")
    return dict(payload, max_total_usd=amount)


def remaining(policy, counts):
    return bool(
        policy and counts.get("model_submit", 0) < policy.limits.max_dispatches.get("model_submit", 0)
    )


def available(tx, store, run_id, stop):
    policy = store.funding.policy
    if not store.grant.can_spend or not _limit(policy, stop["retry_cost"]):
        return False
    row = one(
        tx,
        """SELECT p.dispatch_counts FROM web_purchases p
        WHERE project_id=:p AND purchase_key=:key AND state<>'captured'
          AND (SELECT enabled FROM web_spend_control WHERE singleton)""",
        p=store.project,
        key=purchase_key("episode", run_id),
    )
    return bool(row and remaining(policy, row["dispatch_counts"]))


def exhausted(tx, policy, purchase):
    """Only a durable, priced refusal can release a hold on a writing stop."""
    if purchase["service"] != "episode":
        return False
    row = one(
        tx,
        """SELECT progress->CAST(:summary AS text)->'retry_cost' AS retry FROM episode_production_runs
        WHERE project_id=:p AND run_id=:run AND configuration_hash=:config""",
        p=purchase["project_id"],
        run=purchase["target_id"],
        config=purchase["terms"]["configuration"],
        summary=SUMMARY,
    )
    return bool(
        row
        and row["retry"]
        and (not _limit(policy, row["retry"]) or not remaining(policy, purchase["dispatch_counts"]))
    )
