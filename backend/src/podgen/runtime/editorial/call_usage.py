"""Reserve on submission and replace the reservation when the provider reports usage."""

from podgen.domain import cost_budget
from podgen.domain.errors import ContractError
from podgen.persistence.private_journal.contracts import operation_id


def submit(phase, invocation, output_limit, reserved):
    phase.kind = "submit_intent"
    phase.operation_id = operation_id(phase.step_id, "submit")
    amounts = dict(
        generation_calls=1,
        input_tokens=invocation["input_tokens"],
        output_reserved=output_limit,
        uncertain_calls=1,
    )
    if reserved is not None:
        amounts["cost_microusd"] = reserved
    phase.usage[phase.operation_id] = amounts
    phase.event(
        "submit_intent",
        data=dict(client_request_id=str(invocation["invocation_id"]), output_reserved=output_limit),
    )
    phase.transition("submitting", input_tokens=invocation["input_tokens"])


def response(phase):
    phase.kind = "provider_receipt"
    phase.operation_id = operation_id(phase.step_id, "submit")


def rejected(phase):
    phase.usage[operation_id(phase.step_id, "submit")] = dict(generation_calls=1, rejected_calls=1)


def settle(phase, body, value, manifest):
    usage = value["usage"]
    details = usage.get("input_tokens_details")
    cached = details.get("cached_tokens") if isinstance(details, dict) else None
    amounts = dict(
        generation_calls=1,
        input_tokens=usage.get("input_tokens", phase.invocation.get("input_tokens")) or 0,
        output_tokens=usage["output_tokens"],
        cached_input_tokens=cached
        if type(cached) is int and 0 <= cached <= (usage.get("input_tokens") or 0)
        else 0,
    )
    budget = cost_budget.active(manifest)
    if budget is not None:
        try:
            amounts["cost_microusd"] = cost_budget.charge(budget, body["model"], value)
        except ContractError:
            # Incomplete pricing data cannot release the original reservation.
            return
    phase.usage[phase.operation_id] = amounts
