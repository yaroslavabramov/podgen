"""Explicit run-wide input ceiling, authorized by one archived, proven unsent refusal."""

from podgen.domain.errors import Conflict

from .contracts import RunFailure
from .retry import failed_request, prepare_retry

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
    from .usage import attempt_usage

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

    from .episode_editorial_policy import KEY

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
