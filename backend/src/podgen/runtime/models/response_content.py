"""Shared parsing for live and archived provider responses."""

import json
import re

from podgen.domain.errors import ContractError

from . import compaction


def binding_error(response, request, expected_id):
    if response.get("model") != request["model"]:
        return "provider_model_revision_mismatch"
    if expected_id is not None and response.get("id") != expected_id:
        return "provider_response_id_mismatch"
    metadata = response.get("metadata")
    if not isinstance(metadata, dict) or any(metadata.get(k) != v for k, v in request["metadata"].items()):
        return "provider_response_metadata_mismatch"
    return None


def decode_response(raw, request, expected_id):
    """Validate provider evidence once, before accounting or delivering the response."""
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        value = None
    if not isinstance(value, dict):
        return {}, "provider_malformed_response"
    if error := binding_error(value, request, expected_id):
        return value, error
    identity = value.get("id")
    if not isinstance(identity, str) or not re.fullmatch(r"resp_[A-Za-z0-9_-]+", identity):
        return value, "provider_response_id_missing"
    if value.get("status") == "completed":
        usage = value.get("usage") or {}
        if not isinstance(usage, dict) or any(
            n is not None and (type(n) is not int or not 0 <= n <= 2**63 - 1)
            for n in (usage.get("input_tokens"), usage.get("output_tokens"))
        ):
            return value, "provider_invalid_usage"
    return value, None


def output_text(response, *, web_search=False):
    output = response.get("output")
    if not isinstance(output, list):
        raise ContractError("provider_output_missing")
    parts = []
    for item in output:
        if not isinstance(item, dict):
            raise ContractError("provider_malformed_output")
        if item.get("type") == "web_search_call" and web_search:
            continue
        if item.get("type") == "compaction":
            compaction.validate(item)
            continue
        if item.get("type") == "reasoning":
            continue
        if item.get("type") != "message" or item.get("role") != "assistant":
            raise ContractError("unexpected_provider_tool_or_output")
        if item.get("status") not in (None, "completed"):
            raise ContractError("provider_message_incomplete")
        contents = item.get("content")
        if not isinstance(contents, list):
            raise ContractError("provider_malformed_content")
        for content in contents:
            if not isinstance(content, dict):
                raise ContractError("provider_malformed_content")
            if content.get("type") == "refusal":
                raise ContractError("provider_refused")
            if content.get("type") != "output_text" or not isinstance(content.get("text"), str):
                raise ContractError("provider_output_missing")
            parts.append(content["text"])
    if not parts:
        raise ContractError("provider_output_missing")
    return "".join(parts)
