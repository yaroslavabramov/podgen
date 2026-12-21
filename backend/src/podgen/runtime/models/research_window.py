"""Admission for a normal research turn and its state-saving successor."""

import json
from copy import deepcopy
from dataclasses import dataclass

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import BlobRef
from podgen.domain.errors import Conflict, ContractError

from .research_cache_layout import mark_turn
from .web_search import context_limit, has_web_search

FACT_KEY = "fact_context_policy"
MEASURED = "measured-fact-window/1"
SAVE = "save_working_state"
SAVE_ONLY = dict(type="allowed_tools", mode="required", tools=[dict(type="function", name=SAVE)])

# Local input estimates missed up to 7,322 tokens on archived web turns.
# Saves used up to 4,708 output tokens. Give them all available space, but
# defer an oversized exchange rather than squeezing notes below this floor.
WEB_INPUT_MARGIN = 8192
MIN_SAVE_OUTPUT = 8192


@dataclass(frozen=True)
class TurnPrefix:
    """Usage of one Responses turn replayed verbatim before new tool results."""

    items: int
    tokens: int

    @classmethod
    def from_turn(cls, body, response):
        usage = response.get("usage") or {}
        incoming, outgoing = usage.get("input_tokens"), usage.get("output_tokens")
        if type(incoming) is not int or incoming <= 0 or type(outgoing) is not int or outgoing < 0:
            return None
        return cls(len(body["input"]) + len(response["output"]), incoming + outgoing)


def needs_checkpoint(body, profile, measured_input, policy):
    window = context_limit(body, profile)
    output = profile.output_limit
    if policy == MEASURED:
        if has_web_search(body):
            # A final verdict needs no subsequent save. If tools are called,
            # size the save from the actual results on the next turn.
            return measured_input + output + WEB_INPUT_MARGIN > window
        return measured_input + 2 * output > window
    return measured_input + 2 * output + 4 * 9600 >= window


def is_checkpoint(body):
    return body.get("tool_choice") == SAVE_ONLY or [t.get("name") for t in body["tools"]] == [SAVE]


def fit_checkpoint(body, profile, input_tokens):
    """Set the output limit on the new save request before it is journaled."""
    available = context_limit(body, profile) - input_tokens
    if not has_web_search(body):
        return available >= profile.output_limit
    available -= WEB_INPUT_MARGIN
    if available < min(profile.output_limit, MIN_SAVE_OUTPUT):
        return False
    body["max_output_tokens"] = min(profile.output_limit, available)
    return True


def checkpoint_request(body, *, provider, instructions, prior_input_items=None, defer_latest=False):
    if instructions is None:
        raise ContractError("research_runtime_instructions_required")
    inputs = body["input"]
    instruction = instructions["checkpoint"]
    if defer_latest:
        inputs = inputs[:prior_input_items]
        instruction += instructions["deferred"]
    result = deepcopy(dict(body, input=inputs))
    if provider == "openai":
        # Tool definitions precede the conversation in the cached prefix.
        result.update(tool_choice=deepcopy(SAVE_ONLY), parallel_tool_calls=False)
        # The final tool results won't be sent again after rotation.
        mark_turn(result, reuse_items=prior_input_items)
    else:
        result["tools"] = [t for t in result["tools"] if t.get("name") == SAVE]
    result["input"].append(
        dict(
            role="user",
            content=[dict(type="input_text", text=json.dumps(dict(runtime_checkpoint=instruction)))],
        )
    )
    return result


def preserve_deferred(context, index, request, tail):
    """The frozen paid request omits this exchange, including on an authorized retry."""
    binding = digest(request["input"])
    current = context.history.latest("source_context_deferred_exchange")
    if current and current["data"]["turn_index"] == index:
        if current["data"]["checkpoint_input_hash"] != binding:
            raise Conflict("deferred_checkpoint_changed")
        return
    phase = context.publication()
    blob = phase.blob(json.dumps(tail, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode())
    phase.event(
        "source_context_deferred_exchange",
        data=dict(
            turn_index=index, checkpoint_input_hash=binding, exchange_blob=blob.model_dump(mode="json")
        ),
        history=context.history,
    )
    phase.commit()


def retry_checkpoint_input(context, index, request):
    inputs = request["input"]
    current = context.history.latest("source_context_deferred_exchange")
    if current is None or current["data"]["turn_index"] != index:
        return list(inputs)
    data = current["data"]
    if data["checkpoint_input_hash"] != digest(inputs):
        raise Conflict("deferred_checkpoint_changed")
    ref = context.history.references["source_context_deferred_exchange"][-1]
    tail = json.loads(context.journal.read_blob(ref, BlobRef.model_validate(data["exchange_blob"])))
    return [*inputs[:-1], *tail, inputs[-1]]
