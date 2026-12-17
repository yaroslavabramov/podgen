"""Estimate model input locally before constructing any provider."""

import json

import tiktoken

# Headroom for the already allowed reading/tool turns. Cached and repeated input
# still counts against the technical run ceiling; this does not increase stage/turn limits.
PRODUCTION_RUN_LIMITS = dict(
    max_total_input_tokens=4194304, max_total_output_tokens=393216, max_elapsed_seconds=14400
)


def estimate_input(body):
    """Size text, schemas and tool calls locally. Only the response reports usage."""
    payload = json.dumps(body, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return len(tiktoken.get_encoding("o200k_base").encode_ordinary(payload))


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
