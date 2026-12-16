"""Shared recognition admission for all deliveries in one audio render."""

from decimal import ROUND_CEILING, Decimal, localcontext

from podgen.domain.errors import ContractError
from podgen.persistence.database import query
from podgen.persistence.read_authorization import read_connection

BUDGET_KEY = "recognition-delivery-budget"
INTENT = "audio-recognition-submit-intent/1"


def budget(max_cost_usd):
    return dict(contract="audio-recognition-delivery-budget/1", max_cost_usd=max_cost_usd)


def price_for_delivery(manifest, price):
    proof = manifest["transport_proof"]
    return price_for_frames(proof["sample_frames"], proof["sample_rate_hz"], price.usd_per_audio_minute)


def price_for_frames(frames, sample_rate_hz, usd_per_audio_minute):
    rate = Decimal(usd_per_audio_minute)
    digits = len(rate.as_tuple().digits) + len(str(frames)) + 9
    with localcontext(prec=max(28, digits), rounding=ROUND_CEILING):
        amount = frames * rate / (60 * sample_rate_hz)
        # Reserve in billionths of a dollar, always rounding up a partial unit.
        return amount.quantize(Decimal("0.000000001"))


def admits(journal, config, amount):
    scope = config.delivery_budget_ref
    if scope != journal.ref(BUDGET_KEY):
        raise ContractError("recognition_delivery_budget_binding_mismatch")
    # The audio journal lock serializes this read with all submit intents for this scope.
    # Intent counts include rejected and uncertain outcomes, since payment is unconfirmed.
    with read_connection(journal.repo) as tx:
        journal.base.authorize(tx)
        row = (
            query(
                tx,
                """SELECT b.payload AS budget, (
                   SELECT COALESCE(SUM((r.payload->>'reservation_usd')::numeric), 0)
                   FROM runtime_runtime_refs e JOIN runtime_records r USING(project_id,record_id)
                   WHERE e.project_id=b.project_id AND e.target_record_id=b.record_id
                     AND r.payload->>'contract'=:intent
               ) AS spent FROM runtime_records b WHERE b.project_id=:p AND b.record_id=:scope""",
                p=journal.project,
                scope=scope.record_id,
                intent=INTENT,
            )
            .mappings()
            .one_or_none()
        )
    if row is None or row["budget"] != budget(config.max_cost_usd):
        raise ContractError("recognition_delivery_budget_binding_mismatch")
    return row["spent"] + amount <= Decimal(config.max_cost_usd)
