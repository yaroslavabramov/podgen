"""Version and authorize temporary OpenAI storage for script readings."""

from podgen.domain.errors import Conflict, ContractError
from podgen.writing.model_policy import base_stage

KEY = "reader_response_transport"
VERSION = "openai-reader-background/1"
POLICY_PERMISSION = "temporary_background_responses"
MODEL = "gpt-6.1-terra"


def _eligible(stage, profile):
    return (
        base_stage(stage) == "reader-review"
        and profile.provider == "openai"
        and profile.model_revision_or_alias == MODEL
        and profile.generation_parameters.get("store") is False
        and profile.generation_parameters.get("background") is False
    )


def pin(generation, project, stage, profile):
    if not _eligible(stage, profile):
        return None
    policy = generation.get(project, profile.data_retention_policy_ref).payload
    rules = policy["rules"]
    if rules.get(POLICY_PERMISSION) is not True:
        return None
    if (
        policy["policy_kind"] != "data"
        or rules.get("external_provider") != "openai"
        or rules.get("provider_response_storage") is not False
    ):
        raise ContractError("reader_background_retention_policy_mismatch")
    return VERSION


def for_stage(manifest, stage):
    return manifest.get(KEY) if base_stage(stage) == "reader-review" else None


def compile_body(body, stage, profile, transport):
    if transport is None:
        return body
    if transport != VERSION or not _eligible(stage, profile):
        raise ContractError("unsupported_reader_response_transport")
    return dict(body, background=True)


def temporary_background(body):
    # The legacy compiler requires store=true for any background response.
    return body.get("background") is True and body.get("store") is False


def validate(body, manifest, stage, profile, *, role):
    transport = for_stage(manifest, stage) if role else None
    if temporary_background(body) != (transport == VERSION) or (
        transport is not None and (transport != VERSION or not _eligible(stage, profile))
    ):
        raise Conflict("reader_response_transport_binding_mismatch")
