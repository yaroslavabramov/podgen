from uuid import uuid4

import pytest
from pydantic import ValidationError

from podgen.episodes.production.contracts import ProductionConfig, ProductionSettings
from podgen.episodes.production.topic import speakers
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


def test_hosts_need_one_teller_and_a_bounded_listener():
    pair = hosts()
    assert pair.host("listener").speaker_id == "АННА"
    teller = pair.hosts[0].model_dump()
    with pytest.raises(ValidationError, match="one_teller_and_one_listener"):
        hosts(hosts=[teller, dict(teller, speaker_id="Б")])
    listener = dict(pair.hosts[1].model_dump(), knowledge_boundary=None)
    with pytest.raises(ValidationError, match="listening_host_requires_knowledge_boundary"):
        hosts(hosts=[teller, listener])


def test_dialogue_episode_takes_its_speakers_from_the_show_hosts():
    config = ProductionConfig(
        run_id=uuid4(), topic="t", format="dialogue", hosts=hosts(), settings=settings()
    )
    assert [s["label"] for s in speakers(config)] == ["ПАВЕЛ", "АННА"]
    with pytest.raises(ValidationError, match="dialogue_episode_requires_show_hosts"):
        ProductionConfig(run_id=uuid4(), topic="t", format="dialogue", settings=settings())
    with pytest.raises(ValidationError, match="dialogue_episode_requires_show_hosts"):
        ProductionConfig(run_id=uuid4(), topic="t", hosts=hosts(), settings=settings())


def test_solo_configuration_keeps_its_saved_shape():
    config = ProductionConfig(run_id=uuid4(), topic="t", settings=settings())
    assert "hosts" not in config.model_dump(mode="json")
    assert [s["label"] for s in speakers(config)] == ["РАССКАЗЧИК"]


def test_dialogue_assignment_carries_no_single_narrator_duration_estimate():
    from types import SimpleNamespace

    from podgen.episodes.production.topic import assignment

    config = ProductionConfig(
        run_id=uuid4(), topic="t", format="dialogue", hosts=hosts(), settings=settings()
    )
    reference = SimpleNamespace(estimate=object())
    object.__setattr__(config.settings, "duration_reference", reference)
    assert assignment(config).duration_estimate is None
