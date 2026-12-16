"""Check one fenced job and account for each irreversible action exactly once."""

from podgen.domain.canonical import digest
from podgen.domain.errors import ContractError
from podgen.persistence.database import one
from podgen.runtime.evaluation.total_input_recovery import COST_FAILURE

from . import continuation, ledger, repairs
from .admission import validate_terms
from .policy import FundingDenied
from .receipts import reconcile, references

# These still cross the worker lease and membership gate. They do not generate content.
OBSERVATIONS = frozenset(
    {
        "model_count",
        "model_retrieve",
        "research_count",
        "hosted_research_get",
        "hosted_research_cancel",
        "research_citation_redirect",
        "source_fetch",
        "source_extract",
    }
)


def purchase_query(job, *, lock, dispatch=False):
    """Resolve exactly one purchase, including the original admission and grant."""
    enabled = "(SELECT enabled FROM web_spend_control WHERE singleton FOR SHARE)" if dispatch else "true"
    return (
        f"""
        SELECT p.*,a.terms,{enabled} AS enabled
        FROM web_spend_admissions a JOIN web_purchases p USING(project_id,purchase_key)
        WHERE a.project_id=:p AND a.admission_id=:admission AND p.current_admission=a.admission_id
        AND a.initiator_id=:initiator AND a.grant_revision=:grant_revision AND p.target_id=:target
        AND a.job_id=:job AND a.operation=:operation"""
        + (" FOR UPDATE OF p" if lock else ""),
        dict(
            p=job["project_id"],
            admission=job.get("admission_id"),
            initiator=job["initiator_id"],
            grant_revision=job["grant_revision"],
            target=job.get("run_id") or job.get("audition_id"),
            job=job.get("command_id") or job.get("audition_id"),
            operation=job.get("operation", "preview"),
        ),
    )


def _binding(tx, job, *, lock, dispatch=False):
    sql, params = purchase_query(job, lock=lock, dispatch=dispatch)
    row = one(tx, sql, **params)
    if not row:
        raise FundingDenied("funding_admission_missing")
    if not row["enabled"]:
        raise FundingDenied("new_spending_paused")
    return row


def check_hold(policy, job, purchase):
    if not purchase or not purchase["purchase_key"]:
        raise FundingDenied("funding_admission_missing")
    if purchase["state"] != "held":
        raise FundingDenied("funding_hold_closed")
    terms = purchase["terms"]
    if job.get("operation") == "preview" and job["prepared"].get("manifest_hash") != terms["configuration"]:
        raise FundingDenied("audition_quote_changed")
    try:
        validate_terms(policy, terms)
    except ContractError as exc:
        raise FundingDenied(exc.code) from exc


def verify(tx, policy, job, *, kind=None, identity=None):
    if job.get("operation") == "accept":
        if kind is not None:
            raise FundingDenied("unfunded_external_action")
        return
    dispatch = kind is not None and kind not in OBSERVATIONS
    physical = dispatch and kind != "line_research_unknown"
    purchase = _binding(tx, job, lock=physical, dispatch=physical)
    check_hold(policy, job, purchase)
    terms = purchase["terms"]
    if not dispatch:
        return
    project = job["project_id"]
    if kind == "line_research_unknown":
        if not one(
            tx,
            """
            SELECT 1 FROM web_provider_dispatches d JOIN web_spend_admissions a USING(project_id,admission_id)
            WHERE d.project_id=:p AND d.action='line_research_submit' AND d.physical_id=:identity
            AND a.purchase_key=:key AND d.outcome IN ('confirmed','rejected')""",
            p=project,
            identity=identity,
            key=purchase["purchase_key"],
        ):
            raise FundingDenied("research_charge_unresolved")
        return
    if kind not in terms["dispatches"] or not isinstance(identity, str) or not 0 < len(identity) <= 512:
        raise FundingDenied("unknown_external_action")
    if "repair_delivery" in terms:
        repairs.authorize(terms["repair_delivery"], job["run_id"], kind, identity)
    try:
        refs = references(kind, identity)
    except ValueError as exc:
        raise FundingDenied("invalid_provider_identity") from exc
    count = purchase["dispatch_counts"].get(kind, 0)
    if count >= min(terms["dispatches"][kind], policy.limits.max_dispatches[kind]):
        raise FundingDenied("provider_allowance_exceeded")
    # This runs inside the native submit transaction. Use the just-written
    # reservation when available. An unpriced model must never be submitted.
    row = one(
        tx,
        """
        WITH exposure AS (
            SELECT CASE
                WHEN :action='model_submit' THEN (
                    SELECT (c->'new'->>'cost_microusd')::numeric/1000000
                    FROM execution_entries e CROSS JOIN LATERAL jsonb_array_elements(e.charge_changes) c
                    WHERE e.project_id=:p AND charge_operations @> ARRAY[CAST(:charge AS uuid)]
                      AND c->>'operation_id'=CAST(:charge AS text) ORDER BY e.revision DESC LIMIT 1)
                WHEN :action='line_research_submit' THEN (
                    SELECT (payload->>'reservation_microusd')::numeric / 1000000 FROM runtime_records
                    WHERE project_id=:p AND record_id=CAST(:intent AS uuid))
                WHEN :action IN ('audio_recognition','audio_replacement','audio_localization') THEN (
                    SELECT (payload->>'reservation_usd')::numeric FROM runtime_records
                    WHERE project_id=:p AND record_id=CAST(:intent AS uuid))
                ELSE CAST(:amount AS numeric)
            END AS amount
        ), issued AS (
            INSERT INTO web_provider_dispatches(project_id,action,physical_id,admission_id,reserved_usd)
            SELECT :p,:action,:physical,:id,amount FROM exposure
            WHERE amount>0 AND amount<=CAST(:amount AS numeric)
            ON CONFLICT DO NOTHING RETURNING project_id
        )
        UPDATE web_purchases w SET dispatch_counts=jsonb_set(
            w.dispatch_counts,ARRAY[CAST(:action AS text)],to_jsonb(CAST(:count AS integer)))
        FROM issued WHERE w.project_id=issued.project_id AND w.purchase_key=:key RETURNING 1""",
        p=project,
        action=kind,
        physical=identity,
        id=job["admission_id"],
        charge=refs.get("charge"),
        intent=refs.get("intent"),
        amount=terms["reservations"][kind],
        count=count + 1,
        key=purchase["purchase_key"],
    )
    if not row:
        raise FundingDenied("provider_reservation_not_admitted")


def delivered(tx, purchase):
    """A caller return value or a queue status alone cannot establish delivery."""
    params = dict(
        p=purchase["project_id"], target=purchase["target_id"], config=purchase["terms"]["configuration"]
    )
    if purchase["service"] == "preview":
        return (
            one(
                tx,
                """SELECT 1 FROM web_auditions
            WHERE project_id=:p AND audition_id=:target AND admission_id=:id
            AND prepared->>'manifest_hash'=:config AND status='completed'
            AND result->'master'->>'record_id' IS NOT NULL""",
                id=purchase["current_admission"],
                **params,
            )
            is not None
        )

    row = one(
        tx,
        """
        SELECT progress->'audio_master' AS master, progress->'audio_repairs'->>'audit_id' AS audit,
            CASE WHEN :repair THEN (
                SELECT payload->'parent_subject' FROM runtime_records
                WHERE project_id=:p AND record_id=(progress #>> '{audio_master,ref,record_id}')::uuid
                    AND payload->>'contract'='audio-local-master/1'
            ) END AS parent,
            ARRAY(SELECT item->>'candidate_id' FROM
              jsonb_array_elements(progress->'audio_repairs'->'proposals') item) AS candidates
        FROM episode_production_runs WHERE project_id=:p AND run_id=:target AND configuration_hash=:config
        AND status IN ('assembled','accepted') AND progress->'assembly_ref'->>'record_id' IS NOT NULL""",
        repair=purchase["service"] == "repair",
        **params,
    )
    if not row:
        return False
    if purchase["service"] == "episode":
        return True
    # A later repair can select the same findings on a different recording.
    # Only the direct successor of the quoted master can settle this order.
    expected = purchase["terms"]["repair"]
    return bool(
        row["master"]
        and row["parent"]
        and digest(row["parent"]) == expected["master"]
        and digest(row["master"]) != expected["master"]
        and row["audit"] == expected["audit"]
        and sorted(row["candidates"]) == expected["candidates"]
    )


def close(tx, job, status, code=None, result=None, *, policy):
    if job.get("operation") == "accept" or not job.get("admission_id"):
        return
    project = job["project_id"]
    ledger.account(tx, project, lock=True)
    purchase = _binding(tx, job, lock=True)
    if purchase["state"] != "held":
        return
    # Counts cover the whole purchase and advance atomically with each
    # dispatch. An interrupted job that never left the worker has no exposure.
    unstarted = status == "interrupted" and not purchase["dispatch_counts"]
    pending = reconcile(tx, project, purchase["purchase_key"])
    # Recover a crash between the native assembly commit and the job finish.
    if delivered(tx, purchase):
        ledger.settle(tx, project, purchase, capture=True)
    elif (
        (unstarted or status in ("cancelled", "failed"))
        and not pending.uncertain
        and (
            purchase["service"] != "episode"
            or code != COST_FAILURE
            or continuation.exhausted(tx, policy, purchase)
        )
    ):
        ledger.settle(tx, project, purchase, capture=False)
