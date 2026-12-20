"""Validate model settings before compiling provider requests."""

from podgen.domain.contracts.configuration import ModelProfile
from podgen.domain.errors import ContractError


def profile_role(stage):
    from podgen.writing import plan_editing

    stage = plan_editing.role(stage)
    if stage in ("plan", "plan-revise"):
        return "planner"
    if stage in ("plan-review", "plan-review-revised"):
        return "plan_reviewer"
    return "editorial_reviewer" if stage.startswith(("reader-review", "fact-review")) else "writer"


def validate_profile(profile: ModelProfile, stage):
    role = profile_role(stage)
    if (
        (profile.provider, profile.api_family, profile.adapter_version)
        not in {
            ("openai", "responses", "openai-responses-v1"),
            ("anthropic", "messages", "anthropic-messages-v2"),
        }
        or role not in profile.allowed_roles
        or profile.structured_output_mode != "json_schema"
        or profile.fallback_profile_refs
    ):
        raise ContractError("unsupported_evaluation_profile")
    if profile.output_limit >= profile.context_limit:
        raise ContractError("profile_output_exceeds_context")
    if profile.model_revision_or_alias == "gpt-5.4-2026-03-05" and (
        profile.context_limit > 1050000 or profile.output_limit > 128000
    ):
        raise ContractError("profile_exceeds_documented_model_capacity")
    allowed = {
        "reasoning",
        "text",
        "temperature",
        "top_p",
        "store",
        "background",
        "service_tier",
        "prompt_cache_retention",
    }
    parameters = profile.generation_parameters
    if not isinstance(parameters.get("text", {}), dict) or not isinstance(
        parameters.get("reasoning", {}), dict
    ):
        raise ContractError("invalid_generation_parameter_type")
    if type(parameters.get("store")) is not bool or type(parameters.get("background")) is not bool:
        raise ContractError("explicit_provider_storage_settings_required")
    if parameters.get("reasoning", {}).get("effort") not in ("none", "low", "medium", "high", "xhigh"):
        raise ContractError("invalid_reasoning_effort")
    if parameters.get("text", {}).get("verbosity") not in ("low", "medium", "high"):
        raise ContractError("invalid_text_verbosity")
    if any(
        type(profile.timeout_policy.get(name)) not in (int, float) or profile.timeout_policy[name] <= 0
        for name in ("rpc_timeout_seconds", "poll_deadline_seconds")
    ):
        raise ContractError("invalid_profile_timeout")
    if profile.provider == "anthropic" and (
        parameters["background"]
        or parameters["store"]
        or parameters["reasoning"]["effort"] not in {"low", "medium", "high"}
        or set(parameters) - {"store", "background", "reasoning", "text"}
    ):
        raise ContractError("unsupported_messages_parameters")
    if set(parameters) - allowed:
        raise ContractError("unsupported_generation_parameter")
    if set(parameters.get("text", {})) - {"verbosity"} or set(parameters.get("reasoning", {})) - {"effort"}:
        raise ContractError("unsupported_generation_parameter")
    if parameters.get("background") and not parameters.get("store"):
        raise ContractError("background_requires_explicit_store")
    if (
        profile.model_revision_or_alias.startswith("gpt-5.4")
        and parameters.get("reasoning", {}).get("effort", "none") != "none"
        and {"temperature", "top_p"} & set(parameters)
    ):
        raise ContractError("sampling_parameters_incompatible_with_reasoning")


BASES = ("reader-review", "fact-review")
EXPANSIONS = {"revise-1": "revise-expand-1", "revise-2": "revise-expand-2"}


def base_stage(stage):
    if stage in EXPANSIONS.values():
        return "revise"
    for base in (*BASES, "revise"):
        if stage == base or stage in (base + "-1", base + "-2", base + "-3"):
            return base
    return stage
