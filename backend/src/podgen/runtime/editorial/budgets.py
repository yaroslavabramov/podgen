"""Run limits: elapsed time, total input and authorized retries on resume."""

from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import groupby
from operator import itemgetter
from uuid import UUID, uuid5

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.domain.technical_recovery_policy import KIND as RECOVERY_KIND
from podgen.domain.technical_recovery_policy import MAX_STAGE_REPLACEMENTS, STATES, VERSION
from podgen.persistence.database import query
from podgen.persistence.read_authorization import read_connection
from podgen.runtime.editorial.contracts import RunFailure
from podgen.runtime.editorial.turns import failed_request, prepare_retry
from podgen.runtime.editorial.workflow import stages_for
from podgen.runtime.models.reader_transport import temporary_background
from podgen.runtime.models.reconciliation import retrieve

CONTRACT = "resume-elapsed-authorization/1"


def _identity(run_id, ceiling):
    return uuid5(run_id, f"{CONTRACT}:{ceiling}")


def _valid_ceiling(value):
    return type(value) is int and 0 < value < 2**63


@dataclass(frozen=True)
class ElapsedBudget:
    run_id: UUID
    created_at: datetime
    ceiling: int
    authorizations: tuple = ()

    @classmethod
    def load(cls, journal, manifest, *, requested=None):
        """The caller holds the run lock when requesting a new immutable grant."""
        run_id = UUID(manifest["command"]["run_id"])
        original = manifest["command"]["limits"]["max_elapsed_seconds"]
        if requested is not None and (not _valid_ceiling(requested) or requested <= original):
            raise ContractError("elapsed_allowance_invalid")
        run = journal.run(run_id)
        manifest_hash = digest(manifest)
        manifest_ref = RuntimeRef(record_kind="context_assembly", record_id=run["manifest_id"])
        with read_connection(journal.repo) as tx:
            journal.authorize(tx)
            identities = list(
                query(
                    tx,
                    """SELECT record_id FROM runtime_records
                WHERE project_id=:p AND record_kind='tool_execution'
                  AND podgen_runtime_reference_document(payload)->>'contract'='resume-elapsed-authorization/1'
                  AND podgen_runtime_reference_document(payload)->>'run_id'=:run""",
                    p=journal.project,
                    run=str(run_id),
                ).scalars()
            )
        grants = []
        for offset in range(0, len(identities), 64):
            batch = identities[offset : offset + 64]
            loaded = journal.read_many(
                [RuntimeRef(record_kind="tool_execution", record_id=identity) for identity in batch]
            )
            for identity, grant in zip(batch, loaded, strict=True):
                value = grant.get("max_elapsed_seconds")
                if not _valid_ceiling(value) or identity != _identity(run_id, value):
                    raise Conflict("elapsed_authorization_mismatch")
                try:
                    authorized_at = datetime.fromisoformat(grant["authorized_at"])
                    if authorized_at.tzinfo is None:
                        raise ValueError()
                except (KeyError, ValueError, TypeError):
                    raise Conflict("elapsed_authorization_mismatch") from None
                grants.append(grant)
        ceiling = original
        for grant in sorted(grants, key=lambda value: value["max_elapsed_seconds"]):
            value = grant["max_elapsed_seconds"]
            if (
                grant.get("contract") != CONTRACT
                or grant.get("run_id") != str(run_id)
                or grant.get("actor_id") != str(run["actor_id"])
                or grant.get("manifest_ref") != manifest_ref.model_dump(mode="json")
                or grant.get("manifest_hash") != manifest_hash
                or grant.get("previous_ceiling") != ceiling
                or value <= ceiling
            ):
                raise Conflict("elapsed_authorization_mismatch")
            ceiling = value
        if requested is not None:
            if run["actor_id"] != journal.repo.actor_id:
                raise AccessDenied()
            if requested < ceiling:
                raise ContractError("elapsed_allowance_invalid")
            if requested > ceiling:
                grant = dict(
                    contract=CONTRACT,
                    run_id=str(run_id),
                    actor_id=str(journal.repo.actor_id),
                    manifest_ref=manifest_ref.model_dump(mode="json"),
                    manifest_hash=manifest_hash,
                    previous_ceiling=ceiling,
                    max_elapsed_seconds=requested,
                    authorized_at=datetime.now(timezone.utc).isoformat(),
                )
                journal.record(grant, record_id=_identity(run_id, requested))
                grants.append(grant)
                ceiling = requested
        return cls(run_id, datetime.fromisoformat(manifest["created_at"]), ceiling, tuple(grants))

    def check(self, checkpoint, now):
        elapsed = (now - self.created_at - checkpoint.wait_time(now)).total_seconds()
        if elapsed > self.ceiling:
            raise RunFailure("run_elapsed_budget_exceeded", run_id=self.run_id)


KIND = "total_input_retry"
AUTHORIZATION = "total-input-budget-retry/1"
# The same unsent-turn retry, granted against a run-cost-budget/1 refusal.
COST_AUTHORIZATION = "run-cost-budget-retry/1"
COST_FAILURE = "run_cost_budget_exceeded"


def attempt_snapshot(journal, run_id, *, manifest=None):
    manifest = manifest if manifest is not None else journal.manifest(run_id)
    stages = manifest["stages"]
    rows = journal.attempts_many(run_id, stages)
    return [row for stage in stages for row in rows[stage]]


def _charged_before(journal, manifest, target, rows):
    from podgen.runtime.editorial.turns import attempt_usage

    total = manifest.get("editorial_continuation", {}).get("inherited_usage", {}).get("input", 0)
    for row in rows:
        total += attempt_usage(journal, row, 0, manifest=manifest)["input"]
        if row["invocation_id"] == target["invocation_id"]:
            return total
    raise Conflict("total_input_retry_origin_missing")


def _limit(journal, run_id, manifest, attempts, field, initial):
    rows = attempts if attempts is not None else attempt_snapshot(journal, run_id, manifest=manifest)
    for row in reversed(rows):
        if row["attempt_kind"] == KIND:
            grant = journal.request_record(row)["authorization"]
            if field in grant:
                return grant[field]
    return initial


def effective_ceiling(journal, run_id, *, manifest=None, attempts=None):
    manifest = manifest if manifest is not None else journal.manifest(run_id)
    return _limit(
        journal,
        run_id,
        manifest,
        attempts,
        "max_total_input_tokens",
        manifest["command"]["limits"]["max_total_input_tokens"],
    )


def effective_cost_limit(journal, run_id, *, manifest=None, attempts=None):
    from podgen.domain import cost_budget

    manifest = manifest if manifest is not None else journal.manifest(run_id)
    budget = cost_budget.active(manifest)
    if budget is None:
        return None
    return _limit(journal, run_id, manifest, attempts, "max_limit_microusd", budget["limit_microusd"])


def authorize_total_input_retry(
    journal, command, target_id, ceiling, *, guard, allow_create=True, max_total_usd=None
):
    from podgen.domain import cost_budget

    run = command.run_id
    manifest = journal.manifest(run)
    rows = attempt_snapshot(journal, run, manifest=manifest)
    target = next((row for row in rows if row["invocation_id"] == target_id), None)
    if target is None:
        raise RunFailure("total_input_retry_not_eligible", run_id=run)
    request = failed_request(journal, target)
    reason = request.get("failure_code")
    if (
        request["status"] != "validation_failed"
        or request.get("submitted")
        or reason not in (COST_FAILURE, "run_token_budget_exceeded")
    ):
        raise RunFailure("input_budget_retry_not_eligible", run_id=run, invocation_id=target_id)

    cost = reason == COST_FAILURE
    if cost != (max_total_usd is not None):
        raise RunFailure("run_cost_retry_not_eligible", run_id=run, invocation_id=target_id)
    if cost:
        field, requested, error = "max_limit_microusd", cost_budget.microusd(max_total_usd), "run_cost"
        budget = cost_budget.active(manifest)
        if command.episode_editorial_policy is not None and budget is not None:
            requested -= budget["spent_before_microusd"]
    else:
        field, requested, error = "max_total_input_tokens", ceiling, "total_input"
    for row in rows:
        if row["attempt_kind"] == KIND and row["parent_invocation_id"] == target_id:
            if journal.request_record(row)["authorization"].get(field) != requested:
                raise Conflict(error + "_allowance_changed")
            return row
    if not allow_create or rows[-1] != target:
        raise RunFailure("total_input_retry_not_current", run_id=run, invocation_id=target_id)

    limit = effective_cost_limit if cost else effective_ceiling
    previous = limit(journal, run, manifest=manifest, attempts=rows)
    if previous is None or type(requested) is not int or requested <= previous:
        raise RunFailure(error + "_allowance_invalid", run_id=run, invocation_id=target_id)
    if not cost:
        needed = _charged_before(journal, manifest, target, rows) + request["input_tokens"]
        if not previous < needed <= requested:
            raise RunFailure("total_input_allowance_invalid", run_id=run, invocation_id=target_id)
    guard()
    return prepare_retry(
        journal,
        target,
        request,
        KIND,
        kind=COST_AUTHORIZATION if cost else AUTHORIZATION,
        **{field: requested},
    )


def material_continuation(journal, command):
    """Carry the active parent's exact remaining authorization and cumulative receipts."""
    from podgen.domain.cost_budget import FIELD, active
    from podgen.domain.errors import ContractError
    from podgen.runtime.editorial.workflow import KEY

    parent = command.material_parent_run_id
    with journal.read_operation():
        manifest = journal.manifest(parent)
        budget = active(manifest)
        if (
            manifest["command"].get(KEY) != command.episode_editorial_policy
            or manifest["command"]["case_id"] != command.case_id
        ):
            raise ContractError("episode_writing_budget_parent_mismatch")
        if budget is None:
            raise ContractError("episode_writing_budget_missing")
        head = journal.execution.current_head(parent)
        spent = (head or {}).get("accounting", {}).get(FIELD)
        if type(spent) is not int or spent < 0:
            raise ContractError("episode_writing_cost_accounting_missing")
        limit = effective_cost_limit(journal, parent, manifest=manifest)
    # Keep a zero/exhausted balance so the ordinary budget refusal can be
    # authorized via the same USD recovery action as any other writing stage.
    return dict(
        budget,
        limit_microusd=limit - spent,
        spent_before_microusd=budget["spent_before_microusd"] + spent,
    )


def _recover(journal, rows, gateway, load_profile, guard):

    target = rows[-1]
    request = failed_request(journal, target)
    reason = request.get("failure_code")
    if request["status"] in ("submitting", "waiting"):
        if not request.get("provider_response_id"):
            return None
    elif reason not in {
        "credit_refusal",
        "schema_refusal",
        "submission_acknowledgement_unknown",
        "response_not_retrievable",
        "provider_malformed_response",
        "provider_response_id_missing",
    }:
        return None

    guard()
    metadata = {}
    if reason == "schema_refusal":
        from podgen.runtime.models.messages_tool_policy import KEY
        from podgen.runtime.models.messages_tool_policy import VERSION as TOOL_POLICY

        metadata[KEY] = TOOL_POLICY
    else:
        physical = "turn_index" in request
        source = gateway.for_turn(target, request["turn_index"]) if physical else gateway
        profile = load_profile(journal.request_record(target)["context"]["profile_ref"], target["stage"])
        recovered = retrieve(source, request, profile, guard=guard)
        if recovered is not None:
            phase = journal.publication(target)
            phase.event(
                "technical_reconciliation_completed",
                data=dict(policy=VERSION, previous_status=target["status"]),
            )
            if physical:
                phase.transition("tool_running")
            else:
                phase.transition(
                    "response_completed",
                    provider_id=recovered.get("provider_response_id"),
                    response_record_id=recovered.get("response_record_id"),
                    input_tokens=recovered.get("input_tokens"),
                    output_tokens=recovered.get("output_tokens"),
                )
            return phase.commit()
        if temporary_background(journal.request(request)):
            raise RunFailure(
                "response_not_retrievable"
                if request.get("provider_response_id")
                else "submission_acknowledgement_unknown",
                run_id=target["run_id"],
                invocation_id=target["invocation_id"],
            )
    if sum(row["attempt_kind"] == RECOVERY_KIND for row in rows) >= MAX_STAGE_REPLACEMENTS:
        raise RunFailure(
            "technical_recovery_limit_exhausted",
            run_id=target["run_id"],
            invocation_id=target["invocation_id"],
        )
    return prepare_retry(journal, target, request, RECOVERY_KIND, metadata=metadata)


def resume_current(journal, command, *, gateway, load_profile, guard, attempts):
    for _, group in groupby(attempts, key=itemgetter("stage")):
        rows = list(group)
        current = rows[-1]
        if current["status"] == "completed":
            continue
        if current["status"] not in STATES:
            return None
        try:
            return _recover(journal, rows, gateway, load_profile, guard)
        except RunFailure as error:
            if error.code == "source_tool_retry_not_eligible":
                return None
            raise
    return None


@dataclass(frozen=True, kw_only=True)
class RecoveryRequest:
    """Raise a refused run budget for the exact unsent request named by the target."""

    total_input_target: UUID | None = None
    max_total_input_tokens: int | None = None
    max_total_usd: str | None = None

    @property
    def requested(self):
        return self.total_input_target is not None

    def check_completed(self, journal, command):
        return self.authorize(journal, command, guard=lambda: None, allow_create=False)

    def authorize(self, journal, command, *, guard, allow_create=True):
        target, tokens, usd = self.total_input_target, self.max_total_input_tokens, self.max_total_usd
        if (target is None) != (tokens is None and usd is None) or (tokens is not None and usd is not None):
            raise ContractError("total_input_target_and_allowance_required")
        if target is None:
            return None
        row = authorize_total_input_retry(
            journal, command, target, tokens, guard=guard, allow_create=allow_create, max_total_usd=usd
        )
        if not allow_create:
            return row
        if row["status"] in ("failed", "validation_failed", "outcome_unknown"):
            raise RunFailure(
                "total_input_retry_action_used", run_id=command.run_id, invocation_id=row["invocation_id"]
            )
        if row["status"] == "completed":
            attempts = journal.attempts_many(command.run_id, stages_for(command))
            blocked = [
                rows[-1]
                for rows in attempts.values()
                if rows and rows[-1]["status"] in ("failed", "validation_failed", "outcome_unknown")
            ]
            if blocked:
                raise RunFailure(
                    "total_input_retry_action_used",
                    run_id=command.run_id,
                    invocation_id=blocked[-1]["invocation_id"],
                )
        return row
