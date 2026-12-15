"""Shared show hosts test inputs and helpers."""

from uuid import uuid4

from podgen.episodes.production.contracts import ProductionSettings
from podgen.writing.hosts import ShowHosts
from tests.audio_cases import config as audio_config


def hosts(**changes):
    value = dict(
        revision_id=str(uuid4()),
        words_per_second="2.5",
        situation="Pavel prepared today's story and tells it to Anna, who hears it for the first time.",
        hosts=[
            dict(speaker_id="ПАВЕЛ", display_name="Павел", role="teller", character="calm", voice_id="v1"),
            dict(
                speaker_id="АННА",
                display_name="Анна",
                role="listener",
                character="quick and direct",
                knowledge_boundary="what an educated person knows",
                voice_id="v2",
            ),
        ],
    )
    value.update(changes)
    return ShowHosts.model_validate(value)


def settings():
    model = dict(artifact_id=str(uuid4()), revision_id=str(uuid4()), kind="ModelProfile")
    policy = dict(artifact_id=str(uuid4()), revision_id=str(uuid4()), kind="Policy")
    return ProductionSettings(
        research_instructions="Research the supplied assignment.",
        research_profile=dict(agent="deep-research-preview-04-2026", credential_env="TEST_RESEARCH_KEY"),
        acquisition=dict(
            profile_ref=dict(artifact_id=str(uuid4()), revision_id=str(uuid4()), kind="ProcessingProfile"),
            rights=dict(access_class="public_web", storage_policy_ref=policy, publication_policy_ref=policy),
        ),
        writer_profile_ref=model,
        reviewer_profile_ref=model,
        planner_profile_ref=model,
        plan_reviewer_profile_ref=model,
        audio_profile=audio_config().profiles[0],
        writing_limits=dict(
            max_total_input_tokens=1000, max_total_output_tokens=1000, max_elapsed_seconds=60
        ),
        max_research_jobs=1,
        audio_max_cost_usd="1",
        accepts_variable_research_cost=True,
    )
