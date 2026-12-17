import os
from decimal import Decimal

from podgen.domain.dispatch import is_hosted
from podgen.domain.errors import ContractError

from .budget import admits, price_for_delivery
from .contracts import FidelityConfigV3, prefix
from .deliveries import RetryPolicy, deliveries, latest, rejected, totals
from .prepare import prepare, prepare_delivery
from .processing import from_receipt, process, revisions
from .submission import submit


def state(journal, config):
    return _state(journal, latest(journal, config), revisions(journal, config.audit_id))[0]


def _state(journal, delivery, history):
    key = delivery["key"]
    processed = [r for r in history if from_receipt(r, journal.ref(key + ":receipt").model_dump(mode="json"))]
    if processed and processed[-1]["result"]:
        return "candidates_generated", processed[-1]["result"]["report"]
    if processed and processed[-1]["failure"]:
        return processed[-1]["failure"]["status"], None
    return _delivery_status(delivery), None


def _delivery_status(delivery):
    receipt = delivery["receipt"]
    if not receipt:
        return "outcome_unknown" if delivery["intent"] else "prepared"
    if not receipt["complete"] or receipt["error"]:
        return "outcome_unknown"
    if 200 <= receipt["status_code"] < 300:
        return "receipt_saved"
    if is_hosted():
        if not rejected(receipt):
            return "outcome_unknown"
        if delivery["authorization"]:
            return "retry_exhausted"
    return "provider_rejected"


def _authorize_retry(journal, config, rows, reservation, retry_policy):
    policy = RetryPolicy.model_validate(retry_policy)
    old = rows[-1]
    if not policy.reason.strip() or _delivery_status(old) != "provider_rejected":
        raise ContractError("asr_retry_requires_complete_provider_rejection")
    count, cost = totals(rows)
    if (
        count >= policy.max_total_requests
        or cost + reservation > Decimal(policy.max_total_cost_usd)
        or (isinstance(config, FidelityConfigV3) and not admits(journal, config, reservation))
    ):
        return False
    key = f"{prefix(config.audit_id)}:retry:{len(rows)}"
    journal.put(
        key + ":authorization",
        dict(
            contract="audio-asr-retry-authorization/1",
            policy=policy.model_dump(mode="json"),
            parent_receipt_ref=journal.ref(old["key"] + ":receipt").model_dump(mode="json"),
        ),
    )
    return True


def run(journal, config, transport, *, retry_policy=None, retry_if_rejected=None):
    return run_with_report(
        journal, config, transport, retry_policy=retry_policy, retry_if_rejected=retry_if_rejected
    )[0]


def run_with_report(journal, config, transport, *, retry_policy=None, retry_if_rejected=None):
    with journal.lock():
        manifest, wire = prepare_delivery(journal, config)
        shared = isinstance(config, FidelityConfigV3)
        reservation = (
            price_for_delivery(manifest, config.price) if shared else Decimal(config.reservation_usd)
        )
        with journal.read_operation():
            rows = deliveries(journal, config)
            old = rows[-1]
            # Decide under the journal lock. A prior worker may already have
            # authorized the retry or saved its receipt before advancing the episode.
            if retry_if_rejected and not old["authorization"] and rejected(old["receipt"]):
                retry_policy = retry_if_rejected()
            if retry_policy is not None:
                if not _authorize_retry(journal, config, rows, reservation, retry_policy):
                    return "budget_exhausted", None
                rows = deliveries(journal, config)
            delivery = rows[-1]
            history = revisions(journal, config.audit_id)
            current, report = _state(journal, delivery, history)
            if current not in ("prepared", "receipt_saved"):
                return current, report
            if current == "prepared":
                credential = os.environ.get(config.credential_env)
                if not credential:
                    return "credential_missing", None
                submitted, cost = totals(rows)
                policy = (
                    delivery["authorization"]["policy"]
                    if delivery["authorization"]
                    else dict(max_total_requests=config.max_requests, max_total_cost_usd=config.max_cost_usd)
                )
                if (
                    submitted >= policy["max_total_requests"]
                    or cost + reservation > Decimal(policy["max_total_cost_usd"])
                    or (shared and retry_policy is None and not admits(journal, config, reservation))
                ):
                    return "budget_exhausted", None
        if current == "prepared":
            delivery = submit(
                journal,
                config,
                manifest,
                delivery,
                submitted,
                policy,
                format(reservation, "f") if shared else config.reservation_usd,
                credential,
                transport,
                wire=wire,
            )
            del wire
            current = _delivery_status(delivery)
            if current != "receipt_saved":
                return current, None
        return process(journal, config, manifest, delivery, history)


def reprocess(journal, config, reason):
    if not reason or not reason.strip():
        raise ContractError("fidelity_reprocess_reason_required")
    with journal.lock():
        manifest = prepare(journal, config)
        delivery = latest(journal, config)
        receipt = delivery["receipt"]
        if (
            not receipt
            or not receipt["complete"]
            or receipt["error"]
            or not 200 <= receipt["status_code"] < 300
        ):
            raise ContractError("fidelity_reprocess_requires_complete_success_receipt")
        return process(
            journal, config, manifest, delivery, revisions(journal, config.audit_id), reason=reason
        )[0]
