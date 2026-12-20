from typing import Literal

from pydantic import JsonValue

from .common import ArtifactRef, Contract, PositiveInt, Text


class Policy(Contract):
    policy_kind: Literal["source", "quality", "audio", "data", "operations", "evaluation"]
    rules: dict[str, JsonValue]


class PromptDefinition(Contract):
    role: Text
    template: Text
    placeholders: list[str]
    examples: list[str]
    compiler_version: Text


class ModelProfile(Contract):
    provider: Text
    api_family: Text
    model_id: Text
    model_revision_or_alias: Text
    adapter_version: Text
    allowed_roles: list[str]
    supported_modalities: list[str]
    context_limit: PositiveInt
    output_limit: PositiveInt
    structured_output_mode: Text
    tool_call_mode: Text
    parallel_tool_policy: Text
    generation_parameters: dict[str, JsonValue]
    timeout_policy: dict[str, JsonValue]
    data_retention_policy_ref: ArtifactRef
    caching_policy: dict[str, JsonValue]
    fallback_profile_refs: list[ArtifactRef]
    configured_languages: list[str]


class ProcessingProfile(Contract):
    profile_kind: Literal[
        "extraction",
        "render",
        "recognition",
        "alignment",
        "assembly",
        "delivery",
        "media_decode",
        "calculation",
        "retrieval",
        "context",
        "evaluation",
    ]
    implementation: Text
    version: Text
    configuration: dict[str, JsonValue]
    input_profile_refs: list[ArtifactRef]
