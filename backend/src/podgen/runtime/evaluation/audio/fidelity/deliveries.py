"""Original ASR exchange keeps its historical key; explicit retries add separate exchanges."""

from decimal import Decimal

from pydantic import Field

from podgen.domain.contracts.common import Contract, DecimalString, Text

from .contracts import prefix


def rejected(receipt):
    """Only an explicit refusal proves non-delivery. Timeout and gateway errors remain uncertain."""
    return bool(
        receipt
        and receipt["complete"]
        and not receipt["error"]
        and receipt["status_code"] in (400, 401, 402, 403, 404, 405, 413, 415, 422, 429)
    )


class RetryPolicy(Contract):
    reason: Text
    max_total_requests: int = Field(ge=2, le=3)
    max_total_cost_usd: DecimalString


def deliveries(journal, config):
    root = prefix(config.audit_id)
    key, authorization, rows = root, None, []
    with journal.read_operation():
        while True:
            following = f"{root}:retry:{len(rows) + 1}"
            intent, receipt, next_authorization = journal.get_many(
                [key + ":submit", key + ":receipt", following + ":authorization"]
            )
            rows.append(dict(key=key, authorization=authorization, intent=intent, receipt=receipt))
            if next_authorization is None:
                return rows
            key, authorization = following, next_authorization


def latest(journal, config):
    return deliveries(journal, config)[-1]


def reserved(journal, config):
    return totals(deliveries(journal, config))


def totals(rows):
    return sum(bool(r["intent"]) for r in rows), sum(
        (Decimal(r["intent"]["reservation_usd"]) for r in rows if r["intent"]), Decimal(0)
    )
