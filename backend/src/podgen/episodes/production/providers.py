"""Existing provider adapters with the frozen profiles' original routing."""

import os

from podgen.domain.dispatch import is_hosted
from podgen.domain.errors import ContractError
from podgen.persistence.repository import Repository
from podgen.research.exa.client import KEY as EXA_KEY
from podgen.runtime.evaluation.profiles import load_profiles, role_profiles
from podgen.sources.acquisition.profile import parse_profile


def credentials(repo, project, settings, progress=None):
    generation = Repository(repo.database, repo.objects, repo.actor_id, purpose="generation")
    required = {settings.research_profile.credential_env, settings.audio_profile.credential_env}
    if (progress or {}).get("source_loader"):
        required.add(EXA_KEY)
    if settings.audio_verification is not None:
        required.add(settings.audio_verification.credential_env)
    roles = {
        "draft": settings.writer_profile_ref,
        "fact-review": settings.reviewer_profile_ref,
        "plan": settings.planner_profile_ref,
        "plan-review": settings.plan_reviewer_profile_ref,
    }
    if is_hosted():
        # An older queue entry may predate the sale-time source check.
        refs = (*dict.fromkeys(roles.values()), settings.acquisition.profile_ref)
        *models, source = generation.get_many(project, refs)
        parse_profile(source.payload, hosted=True)
        profiles = role_profiles(roles, models)
    else:
        profiles = load_profiles(generation, project, roles)
    for profile in profiles.values():
        required.add({"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}[profile.provider])
    if any(not os.environ.get(key) for key in required):
        raise ContractError("episode_provider_credential_missing")


def model_provider(profile):
    if profile.provider == "anthropic":
        from podgen.runtime.models.anthropic_provider import AnthropicProvider
        from podgen.runtime.models.messages_versions import api_version

        return AnthropicProvider(
            os.environ.get("ANTHROPIC_API_KEY", ""),
            api_version=api_version(profile.adapter_version),
            timeout_seconds=profile.timeout_policy.get("rpc_timeout_seconds", 1800),
        )
    from podgen.runtime.models.openai_provider import OpenAIProvider

    return OpenAIProvider(
        os.environ.get("OPENAI_API_KEY", ""),
        timeout_seconds=profile.timeout_policy.get("rpc_timeout_seconds", 1800),
    )


def research_provider(profile):
    from podgen.research.hosted.provider import GeminiResearchProvider
    from podgen.research.hosted.transport import HttpTransport

    return GeminiResearchProvider(HttpTransport(profile.request_timeout_seconds))


def research_observer(profile, request):
    """Select the polling transport and fee reader for the saved request."""
    from podgen.research.hosted.contracts import EXA_AGENT

    if request.get("kind") == EXA_AGENT:
        from podgen.research.exa.agent import Agent
        from podgen.research.exa.client import Client

        return Client(profile.request_timeout_seconds), Agent.bind_fee
    return research_provider(profile), None


def recognition_transport(settings):
    from podgen.audio.http import RawAudioTransport

    verification = settings.audio_verification
    return (
        RawAudioTransport(timeout_seconds=verification.recognition.request_timeout_seconds)
        if verification
        else None
    )


def audio_transport():
    from podgen.audio.synthesis.transport import HttpSynthesisTransport

    return HttpSynthesisTransport(timeout_seconds=900)
