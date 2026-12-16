"""Recover priced provider output independently of local media processing."""

from dataclasses import dataclass

from podgen.persistence.database import query
from podgen.runtime.evaluation.audio.contracts import PriceRate
from podgen.runtime.evaluation.audio.costs import estimate


@dataclass(frozen=True)
class _Pricing:
    """A retired synthesis model must still be billable at its original rates."""

    rates: tuple[PriceRate, ...]
    reservation_usd: str


def outputs(tx, project, receipts):
    """One provider receipt can have several local processing attempts, all for the same charge."""
    if not receipts:
        return {}
    rows = query(
        tx,
        """
        SELECT DISTINCT ON (h.record_id) h.record_id AS receipt, a.record_id,
               a.payload->>'contract' AS contract, a.payload #>> '{cost,usd}' AS estimate,
               a.payload->'usage' AS usage,
               a.payload->>'usage_basis' AS basis, p.payload #> '{profile,rates}' AS rates,
               p.payload->>'reservation_usd' AS reservation
        FROM runtime_records h
        JOIN runtime_runtime_refs edge ON edge.project_id=h.project_id AND edge.target_record_id=h.record_id
        JOIN runtime_records a ON a.project_id=h.project_id AND a.record_id=edge.record_id
        LEFT JOIN runtime_records p ON p.project_id=h.project_id
          AND p.record_id=(h.payload #>> '{prepared_ref,record_id}')::uuid
        WHERE h.project_id=:p AND h.record_id=ANY(CAST(:ids AS uuid[]))
          AND a.payload->>'contract' IN ('audio-provider-output/1','audio-local-replacement-take/1')
          AND a.payload #>> '{receipt_ref,record_id}'=h.record_id::text
        ORDER BY h.record_id, (a.payload #>> '{cost,usd}') IS NULL, a.record_id""",
        p=project,
        ids=receipts,
    ).mappings()
    result = {}
    for row in rows:
        amount = row["estimate"]
        if row["contract"] == "audio-provider-output/1":
            amount = _sample_price(row)
        result[row["receipt"]] = dict(record_id=row["record_id"], estimate=amount)
    return result


def _sample_price(row):
    try:
        rates = tuple(PriceRate.model_validate(rate) for rate in row["rates"])
        return estimate(_Pricing(rates, row["reservation"]), row["usage"], row["basis"])["usd"]
    except (ValueError, TypeError, ArithmeticError):
        # Retain the supplier reserve if archived prices cannot be interpreted.
        return None
