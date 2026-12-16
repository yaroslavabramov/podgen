"""Execute one exact synthesis attempt; paid receipts and results stay with this operation."""

import os
from decimal import Decimal

from podgen.audio.synthesis.contracts import PreparedRequest

from . import sample_delivery
from .accounting import OperationLedger
from .accounting import ledger as ledger
from .history_snapshot import baseline as baseline
from .history_snapshot import history as history
from .history_snapshot import usable as usable
from .sample_delivery import prefix as prefix


def execute(journal, manifest, cell, config, transport, **options):
    """Compatibility status API; production owners consume execute_sample's descriptor."""
    return execute_sample(journal, manifest, cell, config, transport, **options).status


def execute_sample(journal, manifest, cell, config, transport, *, retake_reason=None, operation_ledger=None):
    operation = operation_ledger or OperationLedger(journal, manifest)
    operation.totals(journal, manifest)
    try:
        status = _execute(journal, manifest, cell, config, transport, operation, retake_reason)
    except BaseException:
        # SQL/object publication may have committed before its acknowledgement
        # was lost. Never trust this cell's in-memory state after an exception.
        operation.invalidate(cell)
        raise
    finally:
        # Numeric accounting and immutable results are updated from the work just
        # performed, including a submit whose acknowledgement was lost.
        if not operation.is_dirty(cell):
            operation.update(cell)
    return operation.result(cell, status)


def _processed(row, processed):
    revision = dict(
        key=processed.key,
        prepared=processed.prepared,
        result=processed.result,
        failure=processed.failure,
        decoded=processed.decoded,
    )
    if row["processing"] and row["processing"][-1]["key"] == processed.key:
        row["processing"][-1] = revision
    else:
        row["processing"].append(revision)
    row.update(result=processed.result, failure=processed.failure, processing_key=processed.key)
    if processed.audio is not None:
        row["audio"] = processed.audio
    return processed.status


def _execute(journal, manifest, cell, config, transport, operation, retake_reason):
    from .results import process_result, processing_contract

    profile = next(p for p in config.profiles if p.profile_id == cell["profile_id"])
    previous = operation.rows[cell["cell_id"]]
    row = previous[-1] if previous and retake_reason is None else None
    if row:
        if row["result"]:
            return "completed"
        if row["failure"]:
            latest = row["processing"][-1]
            if (
                row["receipt"]
                and latest["prepared"]
                and latest["prepared"]["processing_contract"] != processing_contract(config)
            ):
                from .reprocess import reprocess_attempt

                return _processed(
                    row,
                    reprocess_attempt(
                        journal,
                        config,
                        cell,
                        row,
                        "Resume local processing with "
                        + processing_contract(config)
                        + "; reuse the saved provider receipt.",
                    ),
                )
            return row["failure"]["status"]
        if row["intent"] and row["receipt"] is None:
            return "outcome_unknown"
    credential = os.environ.get(profile.credential_env)
    if not credential and not (row and row["receipt"]):
        journal.put(
            f"unavailable:{cell['cell_id']}",
            dict(
                contract="audio-unavailable/1",
                reason="credential_missing",
                credential_env=profile.credential_env,
            ),
        )
        return "not_configured"
    request = PreparedRequest.model_validate(cell["request"])
    if row is None:
        row = sample_delivery.prepare_attempt(journal, cell, profile, request, previous, retake_reason)
        previous.append(row)
    key, receipt = row["key"], row["receipt"]
    if receipt is None:
        count, committed = operation.totals(journal, manifest)
        if count >= config.max_attempts or committed + Decimal(profile.reservation_usd) > Decimal(
            config.max_cost_usd
        ):
            budget = dict(
                contract="audio-budget-block/1",
                status="budget_exhausted",
                attempts_submitted=count,
                cost_or_reservation_usd=str(committed),
                max_attempts=config.max_attempts,
                max_cost_usd=config.max_cost_usd,
            )
            if row["budget"] is None:
                journal.put(key + ":budget", budget)
                row["budget"] = budget
            return "budget_exhausted"
        response = sample_delivery.submit(journal, row, request, transport, credential)
    else:
        response = sample_delivery.replay(journal, row)
    failure = None
    if not response.complete:
        failure = dict(
            contract="audio-failure/1",
            status="outcome_unknown",
            reason=response.error or "incomplete_http_response",
            receipt_ref=journal.ref(key + ":receipt").model_dump(mode="json"),
        )
    elif not 200 <= response.status_code < 300:
        failure = dict(
            contract="audio-failure/1",
            status="provider_rejected",
            phase="provider",
            http_status=response.status_code,
            receipt_ref=journal.ref(key + ":receipt").model_dump(mode="json"),
        )
    if failure:
        journal.put(key + ":failure", failure)
        row["failure"] = failure
        row["processing"][-1]["failure"] = failure
        return failure["status"]
    return _processed(
        row,
        process_result(
            journal,
            key,
            profile,
            config,
            request,
            response,
            output_key=row["processing_key"],
            attempt=row["prepared"],
            processing=row["processing"][-1]["prepared"],
        ),
    )
