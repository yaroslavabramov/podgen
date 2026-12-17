"""Prepare one model request and submit it once under the step's database key."""

from podgen.domain import cost_budget
from podgen.domain.dispatch import publishing
from podgen.domain.errors import AccessDenied, ContractError, RunFailure
from podgen.runtime.models import provider_contracts, reader_transport
from podgen.runtime.models.contracts import ProviderFault
from podgen.runtime.models.web_search import context_limit
from podgen.writing.projections import CONTRACT

from .. import call_usage, input_budget_recovery, wire_budget


def _prepare(phase, profile, manifest, request, input_limits, estimated_input):
    row = phase.invocation
    body, record = request
    stage = body["metadata"].get("podgen_stage", row.get("stage"))
    provider_contracts.validate(manifest, stage, profile)
    reader_transport.validate(body, manifest, row.get("stage"), profile, role=row["operation_kind"] == "role")
    context = record["context"]
    contract = context.get("role_input_contract")
    if manifest.get("input_contract") == CONTRACT:
        if contract != CONTRACT:
            raise ContractError("role_input_contract_changed")
        if (
            "role_projection_version" in manifest
            and context.get("role_projection_version") != manifest["role_projection_version"]
        ):
            raise ContractError("role_projection_version_mismatch")
    if input_limits is None:
        input_limits = input_budget_recovery.effective_limits(phase.owner, row, manifest=manifest)
    local = wire_budget.resolved_limits(input_limits, profile)
    if contract == CONTRACT:
        sizes = wire_budget.visible_sizes(body)
        phase.event("role_input_measurement", data=dict(visible_bytes=sizes, limits=local))
        if local["visible_bytes"] is not None and sizes["total"] > local["visible_bytes"]:
            raise ContractError("role_visible_byte_budget_exceeded")
    elif contract is not None:
        raise ContractError("unknown_role_input_contract")
    size = estimated_input if estimated_input is not None else wire_budget.estimate_input(body)
    if contract == CONTRACT and size > local["input_tokens"]:
        phase.transition("validation_failed", input_tokens=size)
        raise ContractError("role_input_token_budget_exceeded")
    if size + profile.output_limit > context_limit(body, profile):
        raise ContractError("context_capacity_exceeded")
    return size, stage


def _reserve(gateway, body, manifest, stage, limits, totals, size, output):
    if totals["input"] + size > 2**63 - 1 or totals["output"] + output > 2**63 - 1:
        raise ContractError("run_token_usage_overflow")
    budget = cost_budget.active(manifest)
    if budget is None:
        ceiling = gateway.total_input_ceiling
        if ceiling is None:
            ceiling = limits.max_total_input_tokens
        if totals["input"] + size > ceiling or totals["output"] + output > limits.max_total_output_tokens:
            raise ContractError("run_token_budget_exceeded")
        return None, None
    cost = cost_budget.request_reservation(budget, body, size, output)
    ceiling = cost_budget.stage_ceiling(budget, stage, gateway.cost_limit_microusd)
    return cost, ceiling - cost


def submit(
    gateway, phase, profile, request, manifest, *, limits, totals, guard, input_limits, estimated_input
):
    row, body = phase.invocation, request[0]
    size = None
    try:
        size, stage = _prepare(phase, profile, manifest, request, input_limits, estimated_input)
        cost, remaining = _reserve(gateway, body, manifest, stage, limits, totals, size, profile.output_limit)
        provider = gateway.provider_factory(profile)
    except AccessDenied:
        raise
    except ProviderFault as fault:
        gateway._fault(row, fault, "provider_initialization", phase=phase)
    except (ContractError, RunFailure) as error:
        if error.code == "run_token_budget_exceeded" and size is not None:
            phase.transition("validation_failed", input_tokens=size)
        gateway._fail(row, error.code, status="validation_failed", phase=phase)

    # A budget refusal rolls back the submission. Keep the original request
    # available for that outcome without a second write on successful dispatch.
    dispatch = phase.for_submission() if cost is not None else phase
    dispatch.remaining_before_submit = remaining
    identity = str(row["invocation_id"])
    try:
        with publishing("model_submit", identity, checkpoint=True):
            call_usage.submit(dispatch, row, profile.output_limit, cost, size)
            sent = dispatch.commit(guard=guard)
    except RunFailure as error:
        if error.code != "run_cost_budget_exceeded":
            raise
        phase.transition("validation_failed", input_tokens=size, required_microusd=cost)
        gateway._fail(row, error.code, status="validation_failed", phase=phase)
    try:
        reply = provider.submit(body, client_request_id=identity)
    except ProviderFault as fault:
        gateway._fault(sent, fault, "submit")
    raw = gateway._archive_reply(
        sent, reply, body, expected_id=sent.get("provider_response_id"), manifest_snapshot=manifest
    )
    return sent, provider, raw
