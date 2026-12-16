"""Explicit candidate configuration creation, without qualification or production approval."""

from typing import NamedTuple
from uuid import uuid4, uuid5

from podgen.domain.contracts.common import ArtifactRef, CodeProducer
from podgen.domain.contracts.configuration import ModelProfile
from podgen.domain.errors import ContractError
from podgen.runtime.evaluation.compiler import COMPILER_VERSION, validate_profile
from podgen.runtime.models import reader_transport
from podgen.runtime.models.messages_versions import CURRENT_ADAPTER


def create_profile(
    repo,
    project,
    *,
    model,
    provider="openai",
    context_limit,
    output_limit=65536,
    reasoning_effort="high",
    verbosity="high",
    timeout_seconds=1800,
    background=False,
    store=False,
    allow_reader_background=False,
    operation_id=None,
    roles=None,
):
    if provider not in {"openai", "anthropic"}:
        raise ContractError("unsupported_model_provider")
    if provider == "anthropic" and (background or store or reasoning_effort not in {"low", "medium", "high"}):
        raise ContractError("unsupported_messages_parameters")
    operation_id = operation_id or uuid4()
    producer = CodeProducer(
        kind="code",
        component=f"candidate-{provider}-profile",
        build_id=COMPILER_VERSION,
        operation_id=operation_id,
    )
    if background and not store:
        raise ValueError("background_requires_explicit_store")
    if allow_reader_background and (
        provider != "openai"
        or model != reader_transport.MODEL
        or background
        or store
        or roles is not None
        and "editorial_reviewer" not in roles
    ):
        raise ContractError("unsupported_reader_background_profile")
    policy = repo.create(
        project,
        "Policy",
        dict(
            policy_kind="data",
            rules={
                "configuration_only": True,
                "external_provider": provider,
                "provider_response_storage": store,
                **({reader_transport.POLICY_PERMISSION: True} if allow_reader_background else {}),
                "app_archive_audience": "evaluator",
                "production_qualification": False,
            },
        ),
        producer=producer,
        operation_id=uuid5(operation_id, "data-policy"),
    )
    return repo.create(
        project,
        "ModelProfile",
        dict(
            provider=provider,
            api_family="messages" if provider == "anthropic" else "responses",
            model_id=model,
            model_revision_or_alias=model,
            adapter_version=CURRENT_ADAPTER if provider == "anthropic" else "openai-responses-v1",
            allowed_roles=roles if roles is not None else ["writer", "editorial_reviewer"],
            supported_modalities=["text"],
            context_limit=context_limit,
            output_limit=output_limit,
            structured_output_mode="json_schema",
            tool_call_mode="none",
            parallel_tool_policy="disabled",
            generation_parameters=dict(
                reasoning={"effort": reasoning_effort},
                text={"verbosity": verbosity},
                store=store,
                background=background,
            ),
            timeout_policy=dict(rpc_timeout_seconds=timeout_seconds, poll_deadline_seconds=timeout_seconds),
            data_retention_policy_ref=policy.ref.model_dump(mode="json"),
            caching_policy={"application_result_reuse": "same_invocation_only"},
            fallback_profile_refs=[],
            configured_languages=["ru"],
        ),
        producer=producer,
        operation_id=uuid5(operation_id, "model-profile"),
    )


def load_profile(generation, project, ref, stage):
    if ref.kind != "ModelProfile":
        raise ContractError("expected_model_profile")
    profile = ModelProfile.model_validate(generation.get(project, ref).payload)
    validate_profile(profile, stage)
    return profile


class Assignment(NamedTuple):
    model: ArtifactRef
    prompt: ArtifactRef
    profile: ModelProfile
    template: str


def new_assignments(command, roles, profiles, prompts, templates):
    # Planning stages can share a single published prompt revision.
    published = {}
    for stage, profile_ref in roles.items():
        prompt = ArtifactRef.model_validate(prompts[stage])
        template = published.setdefault(prompt, templates[stage])
        yield (command.run_id, stage), Assignment(profile_ref, prompt, profiles[profile_ref], template)


def stage_assignment(journal, generation, command, profile_ref, stage, prompt_ref, *, need_prompt=False):
    """Consume a new commission once under the run lock, or restore it from the archive."""
    fresh = getattr(journal, "open_stages", {}).pop((command.run_id, stage), None)
    if fresh is not None:
        model, prompt, profile, template = fresh
        if profile_ref != model or ArtifactRef.model_validate(prompt_ref) != prompt:
            raise ContractError("stage_assignment_changed")
        return None, profile.model_copy(deep=True), {stage: template}
    with journal.read_operation(generation):
        invocation = journal.invocation(command.run_id, stage)
        profile, prompts = load_assignment(
            generation,
            command.project_id,
            profile_ref,
            stage,
            {stage: prompt_ref} if need_prompt or invocation is None else {},
        )
    return invocation, profile, prompts


def load_assignment(generation, project, profile_ref, stage, prompts):
    """Read the model and exactly the prompts needed for this commission in one snapshot."""
    if profile_ref.kind != "ModelProfile":
        raise ContractError("expected_model_profile")
    references = [ArtifactRef.model_validate(value) for value in prompts.values()]
    if any(ref.kind != "PromptDefinition" for ref in references):
        raise ContractError("expected_prompt_definition")
    model, *templates = generation.get_many(project, [profile_ref, *references])
    profile = role_profiles({stage: profile_ref}, [model])[profile_ref]
    return profile, {role: row.payload["template"] for role, row in zip(prompts, templates, strict=True)}


def load_profiles(generation, project, roles):
    """Authorize one bounded set of profiles, then validate every role separately."""
    refs = tuple(dict.fromkeys(roles.values()))
    if any(ref.kind != "ModelProfile" for ref in refs):
        raise ContractError("expected_model_profile")
    return role_profiles(roles, generation.get_many(project, refs))


def role_profiles(roles, revisions):
    """Validate a verified batch that can be part of a larger configuration read."""
    profiles = {row.ref: ModelProfile.model_validate(row.payload) for row in revisions}
    for stage, ref in roles.items():
        if ref not in profiles:
            raise ContractError("expected_model_profile")
        validate_profile(profiles[ref], stage)
    return profiles
