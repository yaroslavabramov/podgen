"""A run pin for reusable request prefixes and stable revision ID schemas."""

from podgen.domain.errors import ContractError

KEY = "prompt_cache_layout"
VERSION = "research-role-prefix/2"


def validate(value):
    if value is not None and value != VERSION:
        raise ContractError("unsupported_prompt_cache_layout")
    return value


def from_manifest(manifest):
    value = validate(manifest.get(KEY))
    return value
