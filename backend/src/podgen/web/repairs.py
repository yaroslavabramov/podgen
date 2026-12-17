"""Resolve a repair retry from confirmed selections and immutable audio receipts."""

from decimal import Decimal

from podgen.domain.errors import Conflict, ContractError
from podgen.episodes.production.contracts import ProductionConfig
from podgen.episodes.production.recognition import verified_render_id
from podgen.episodes.production.repair_delivery import VERSION, RepairAttempt
from podgen.episodes.production.repair_targets import proposal_id
from podgen.persistence.database import query
from podgen.runtime.recording.journal import record_id
from podgen.runtime.recording.local_replacement.attempts import receipt_state
from podgen.runtime.recording.local_replacement.contracts import prefix


def _submitted(tx, project, run, targets, render):
    # A rejected batch may include proposals with no submission yet. A command
    # alone never proves that anything was sent. Only its native intents do.
    batches = query(
        tx,
        """SELECT DISTINCT jsonb_object_keys(payload#>'{repair_delivery,targets}')
           FROM web_commands WHERE project_id=:p AND run_id=:run AND operation='repair'
           AND (payload#>'{repair_delivery,targets}') ?| CAST(:targets AS text[])""",
        p=project,
        run=run,
        targets=list(targets),
    ).scalars()
    approvals = [record_id(render, prefix(t) + ":approval") for t in batches]
    if not approvals:
        return {}
    rows = query(
        tx,
        """SELECT r.payload->>'attempt_key' AS key, r.payload->'selection' AS selection,
                  r.payload->>'contract' AS contract
           FROM runtime_runtime_refs e JOIN runtime_records r USING(project_id,record_id)
           WHERE e.project_id=:p AND e.target_record_id=ANY(CAST(:ids AS uuid[]))
           AND r.payload->>'contract' IN ('audio-local-replacement-submit-intent/1','audio-local-asr-submit/1')""",
        p=project,
        ids=approvals,
    ).mappings()
    submitted = {}
    for row in rows:
        selection = row["selection"]
        if selection and targets.keys() & set(selection) and targets.keys() != set(selection):
            raise Conflict("repair_requires_original_selection")
        action = (
            "audio_localization" if row["contract"] == "audio-local-asr-submit/1" else "audio_replacement"
        )
        identity = f"{render}:{row['key']}"
        attempt = RepairAttempt.resolve(run, action, identity)
        if attempt.target in targets:
            submitted[identity] = (action, attempt)
    return submitted


def _receipts(tx, project, ids):
    if not ids:
        return {}
    rows = query(
        tx,
        """
        SELECT record_id, payload->>'contract' AS contract, payload->'complete' AS complete,
            payload->'error' AS error, payload->'status_code' AS status_code,
            payload#>'{approval,max_cost_usd}' AS replacement_limit,
            payload#>'{approval,localization_budget,max_cost_usd}' AS localization_limit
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
    render = verified_render_id(run)
    approvals = {target: record_id(render, prefix(target) + ":approval") for target in targets}
    issued = _submitted(tx, project, run, targets, render)
    ids = [attempt.receipt_id for _, attempt in issued.values()]
    facts = _receipts(tx, project, [*ids, *approvals.values()]) if ids else {}
    settings = config.settings
    rates = {
        "audio_localization": Decimal(settings.audio_verification.reservation_usd),
        "audio_replacement": Decimal(settings.audio_profile.reservation_usd),
    }
    exposure = len(targets) * sum(rates.values())
    for action, attempt in issued.values():
        state = receipt_state(facts.get(attempt.receipt_id))
        if state == "outcome_unknown":
            raise Conflict("episode_repair_outcome_unknown")
        if state != "provider_rejected":
            continue
        target = attempt.target
        approval = facts.get(approvals[target], {})
        limit = approval.get("localization_limit" if action == "audio_localization" else "replacement_limit")
        if attempt.number != 1 or limit is None or Decimal(limit) < rates[action] * 2:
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
