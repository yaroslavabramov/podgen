"""Usage of model turns: reservations, provider-reported usage, refusals without generation and local input estimates."""

import json
from dataclasses import dataclass

import tiktoken

from podgen.domain import cost_budget
from podgen.domain.errors import ContractError
from podgen.persistence.private_journal.contracts import operation_id
from podgen.runtime.editorial.turns import rows
from podgen.runtime.editorial.workflow import load_unique_json
from podgen.runtime.models import compaction
from podgen.runtime.models.messages_tool_policy import KEY, NAVIGATION
from podgen.runtime.models.messages_wire import messages_request
from podgen.runtime.requests.source_tool_contract import KEY as TOOL_KEY
from podgen.runtime.requests.source_tool_contract import applies

SCHEMA_MESSAGES = frozenset(
    {
        "The compiled grammar is too large, which would cause performance issues. Simplify your tool schemas or reduce the number of strict tools.",
        "Schema is too complex for compilation.",
    }
)


def credit(response):
    try:
        return (
            isinstance(response, dict)
            and response.get("id") is None
            and response.get("response_id") is None
            and response["error"]["code"] == "credit_balance_exhausted"
            and response["error"].get("response_id") is None
        )
    except (KeyError, TypeError, AttributeError):
        return False


def schema(response, request, native):
    try:
        return (
            response.get("type") == "error"
            and response.get("id") is None
            and response.get("response_id") is None
            and response.get("usage") is None
            and response["error"].get("type") == "invalid_request_error"
            and response["error"].get("message") in SCHEMA_MESSAGES
            and not any(response["error"].get(key) is not None for key in ("id", "response_id", "usage"))
            and request["model"].startswith("claude-")
            and KEY not in request.get("metadata", {})
            and any(
                tool.get("strict") is True and tool.get("name") in NAVIGATION
                for tool in native.get("tools", [])
            )
            and native == messages_request(request)
        )
    except (KeyError, TypeError, AttributeError, ValueError):
        return False


def incoming(journal, invocation, fault, operation):
    if operation != "submit" or fault.ambiguous or fault.reply is None:
        return None

    try:
        response = load_unique_json(fault.reply.body)
        if fault.code == "provider_http_429" and fault.reply.status_code == 429 and credit(response):
            return "credit_refusal"
        if (
            fault.code == "provider_http_400"
            and fault.reply.status_code == 400
            and fault.reply.request_body is not None
        ):
            request = journal.request(invocation)
            native = load_unique_json(fault.reply.request_body)
            if schema(response, request, native):
                return "schema_refusal"
    except (ValueError, TypeError):
        return None
    return None


def refused_without_generation(row):
    return row["status"] == "failed" and row.get("failure_code") in ("credit_refusal", "schema_refusal")


def charged(row):

    return row.get("submitted", False) and not refused_without_generation(row)


def usage(journal, root, output_limit):
    return summarize(rows(journal, root), output_limit)


def summarize(turns, output_limit):
    usage = dict(input=0, output=0, known_output=0, unknown=False)
    for row in turns:
        accumulate(usage, row, output_limit)
    return usage


def accumulate(usage, row, output_limit):
    if charged(row):
        output = row.get("output_tokens")
        usage["input"] += row.get("input_tokens") or 0
        usage["output"] += output if output is not None else output_limit
        usage["known_output"] += output or 0
        usage["unknown"] |= output is None


def submit(phase, invocation, output_limit, reserved, estimate):
    phase.kind = "submit_intent"
    phase.operation_id = operation_id(phase.step_id, "submit")
    amounts = dict(
        generation_calls=1,
        input_reserved=estimate,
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
    phase.transition("submitting", input_tokens=estimate, submitted=True)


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
        input_tokens=usage.get("input_tokens") or 0,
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


PRODUCTION_RUN_LIMITS = dict(
    max_total_input_tokens=4194304, max_total_output_tokens=393216, max_elapsed_seconds=14400
)


def _serialized_tokens(value):
    payload = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return len(tiktoken.get_encoding("o200k_base").encode_ordinary(payload))


def estimate_input(body):
    """Estimate the full request for a reservation. Only the response reports usage."""
    return _serialized_tokens(body)


@dataclass(frozen=True)
class InputSize:
    window: int
    reservation: int


@dataclass(frozen=True)
class MeasuredPrefix:
    items: int
    tokens: int


def continuation(body, response, provider):
    """Only an unbroken Responses prefix has a usable prior token count."""
    if provider != "openai" or any(item.get("type") == "compaction" for item in response["output"]):
        return None
    usage = response.get("usage") or {}
    incoming, outgoing = usage.get("input_tokens"), usage.get("output_tokens")
    if type(incoming) is not int or incoming <= 0 or type(outgoing) is not int or outgoing < 0:
        return None
    return MeasuredPrefix(len(body["input"]) + len(response["output"]), incoming + outgoing)


def input_size(body, prefix=None):
    # After the first continuation the receipt prices the entire reused
    # prefix, including encrypted items. Count only newly appended results.
    if prefix is not None:
        tokens = prefix.tokens + _serialized_tokens({"input": body["input"][prefix.items :]})
        return InputSize(tokens, tokens)
    inputs = compaction.active_input(body["input"])
    request = dict(body, input=inputs)
    wire = estimate_input(request)
    if not any("encrypted_content" in item for item in inputs):
        return InputSize(wire, wire)
    # No receipt yet for the compacted prefix. Use a conservative one-turn
    # spend reservation, never a ciphertext length as a window rejection.
    visible = [{k: v for k, v in item.items() if k != "encrypted_content"} for item in inputs]
    return InputSize(estimate_input(dict(request, input=visible)), wire)


def visible_sizes(body):
    values = dict(instructions=body["instructions"], input=body["input"])
    if "format" in body["text"]:
        values["schema"] = body["text"]["format"]["schema"]
    if body.get("tools"):
        values["tools"] = body["tools"]
    sizes = {
        name: len(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode())
        for name, value in values.items()
    }
    return dict(**sizes, total=sum(sizes.values()))


def unsent_without_generation(row):
    return (
        row["status"] == "validation_failed"
        and not row.get("submitted")
        and row.get("failure_code") in ("run_token_budget_exceeded", "run_cost_budget_exceeded")
    )


def attempt_usage(journal, row, output_reservation, *, manifest=None):

    if row["status"] == "completed" and row["input_tokens"] is not None and row["output_tokens"] is not None:
        return dict(input=row["input_tokens"], output=row["output_tokens"])
    if row["operation_kind"] == "role" and applies(
        row["stage"], (manifest if manifest is not None else journal.manifest(row["run_id"])).get(TOOL_KEY)
    ):
        value = usage(journal, row, output_reservation)
        return dict(input=value["input"], output=value["output"])
    if unsent_without_generation(row) or refused_without_generation(row):
        return dict(input=0, output=0)
    return dict(
        input=row["input_tokens"] or 0,
        output=row["output_tokens"] if row["output_tokens"] is not None else output_reservation,
    )


def prior_attempt_usage(journal, invocation, profile, *, manifest=None):
    if invocation["attempt_index"] == 0:
        return dict(input=0, output=0)
    if manifest is None:
        manifest = journal.manifest(invocation["run_id"])
    prior = [
        attempt_usage(journal, row, profile.output_limit, manifest=manifest)
        for row in journal.attempts(invocation["run_id"], invocation["stage"])
        if row["attempt_index"] < invocation["attempt_index"]
    ]
    return {key: sum(row[key] for row in prior) for key in ("input", "output")}
