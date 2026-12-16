"""Resolve a repair retry from confirmed selections and immutable audio receipts."""

from decimal import Decimal

from podgen.domain.errors import Conflict, ContractError
from podgen.episodes.production.contracts import ProductionConfig
from podgen.episodes.production.recognition import verified_render_id
from podgen.episodes.production.repair_delivery import VERSION, RepairAttempt
from podgen.episodes.production.repair_targets import proposal_id
from podgen.persistence.database import query
from podgen.runtime.evaluation.audio.journal import record_id
from podgen.runtime.evaluation.audio.local_replacement.attempts import receipt_state
from podgen.runtime.evaluation.audio.local_replacement.contracts import prefix


def _history(tx, project, run, targets):
    # A partial batch retains even the targets that were never submitted.
    return (
        query(
            tx,
            """
        SELECT d.action,d.physical_id,c.payload->'repair_delivery' AS delivery
        FROM web_generation_requests d
        JOIN web_commands c ON c.project_id=d.project_id AND c.command_id=d.job_id
        WHERE d.project_id=:p AND d.target_id=:run AND c.operation='repair'
          AND (c.payload#>'{repair_delivery,targets}') ?| CAST(:targets AS text[])
        """,
            p=project,
            run=run,
            targets=list(targets),
        )
        .mappings()
        .all()
    )


def _receipts(tx, project, ids):
    if not ids:
        return {}
    rows = query(
        tx,
        """
        SELECT record_id, payload->>'contract' AS contract, payload->'complete' AS complete,
            payload->'error' AS error, payload->'status_code' AS status_code,
            payload#>'{approval,max_requests}' AS replacement_limit,
            payload#>'{approval,localization_budget,max_requests}' AS localization_limit
        FROM runtime_records
        WHERE project_id=:p AND record_id=ANY(CAST(:ids AS uuid[]))""",
        p=project,
        ids=ids,
    ).mappings()
    return {r["record_id"]: r for r in rows}


def resolve(tx, project, row, payload, limits):
    run = row["run_id"]
    config = ProductionConfig.model_validate(row["configuration"])
    progress = row["progress"]
    audit = progress["audio_verification"]
    master = progress.get("audio_master") or audit["master"]
    candidates = payload["candidate_ids"]
    targets = {str(proposal_id(run, audit, master, c)): None for c in candidates}
    if not targets or len(targets) != len(candidates):
        raise ContractError("repair_requires_unique_findings")
    if master != audit["master"] and not set(candidates) <= {
        p["candidate_id"] for p in progress["audio_repairs"]["proposals"]
    }:
        raise Conflict("episode_repair_requires_current_replacement")
    if len(targets) > limits.repair_limit(config):
        raise ContractError("generation_limit_exceeded")
    history = _history(tx, project, run, targets)
    render = verified_render_id(run)
    approvals = {target: record_id(render, prefix(target) + ":approval") for target in targets}
    issued = {}
    for previous in history:
        if previous["delivery"]["targets"].keys() != targets.keys():
            raise Conflict("repair_requires_original_selection")
        physical = previous["physical_id"]
        issued[physical] = RepairAttempt.resolve(run, previous["action"], physical)
    ids = [attempt.receipt_id for attempt in issued.values()]
    facts = _receipts(tx, project, [*ids, *approvals.values()]) if ids else {}
    settings = config.settings
    rates = {
        "audio_localization": Decimal(settings.audio_verification.reservation_usd),
        "audio_replacement": Decimal(settings.audio_profile.reservation_usd),
    }
    exposure = len(targets) * sum(rates.values())
    for previous in history:
        physical = previous["physical_id"]
        attempt = issued[physical]
        state = receipt_state(facts.get(attempt.receipt_id))
        if state == "outcome_unknown":
            raise Conflict("episode_repair_outcome_unknown")
        if state != "provider_rejected":
            continue
        action = previous["action"]
        target = attempt.target
        if target not in targets:
            raise Conflict("repair_requires_original_selection")
        approval = facts.get(approvals[target], {})
        limit = approval.get("localization_limit" if action == "audio_localization" else "replacement_limit")
        if attempt.number != 1 or previous["delivery"]["version"] != VERSION or limit != 2:
            raise Conflict("episode_repair_retry_exhausted")
        exposure += rates[action]
        if attempt.retry_id not in issued:
            targets[target] = action
    retry = any(targets.values())
    if retry and not payload.get("retry_repair"):
        raise Conflict("episode_repair_retry_required")
    if payload.get("retry_repair") and not retry:
        raise Conflict("episode_repair_retry_unavailable")
    limits.require(max_repair_usd=exposure)
    return dict(payload, repair_delivery=dict(version=VERSION, targets=targets))
