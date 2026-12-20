"""Translate the user's topic into ordinary role data, without prescribing an answer."""

from uuid import uuid5

from podgen.research.hosted.contracts import ResearchConfig
from podgen.research.materials.assignment import Assignment
from podgen.writing.prompts.text import text as prompt_text
from podgen.writing.story_planning import NARRATOR

from . import dossier, duration_reference


def speakers(config):
    register = prompt_text("cast", "speech_register")
    if config.hosts is None:
        return [
            dict(
                label=config.speaker_label,
                function=config.narrator_character or NARRATOR,
                speech_register=register,
            )
        ]
    return [
        dict(label=host.speaker_id, function=host.character, speech_register=register)
        for host in config.hosts.hosts
    ]


def assignment(config, *, progress=None):
    return Assignment(
        key=str(config.run_id),
        title=config.topic,
        question=config.topic,
        audience=config.audience,
        listener_outcome=config.topic,
        format=config.format,
        output_language=config.output_language,
        speakers=speakers(config),
        duration=dict(
            target_seconds=config.target_seconds,
            min_seconds=config.min_seconds,
            max_seconds=config.max_seconds,
        ),
        knowledge_cutoff=config.knowledge_cutoff,
        duration_estimate=duration_reference.for_assignment(config, progress),
        required_topics=[],
        excluded_topics=[],
        style_guidance=[],
    )


def initial_research_id(config):
    return uuid5(config.run_id, "initial-research/1")


def initial_research(config, *, progress=None):
    """Preview a fresh commission or recover the policy chosen at episode creation."""
    configured = config.settings.research_instructions
    version = (
        dossier.select(configured) if progress is None else progress.get(dossier.KEY, dossier.CONFIGURED)
    )
    return ResearchConfig(
        run_id=initial_research_id(config),
        instructions=dossier.instructions(version, configured),
        profile=config.settings.research_profile,
        assignment=dict(
            user_request=config.topic,
            main_question=config.topic,
            output_language=config.output_language,
            audience=config.audience,
            episode=dict(
                format=config.format,
                target_seconds=config.target_seconds,
                min_seconds=config.min_seconds,
                max_seconds=config.max_seconds,
            ),
            scope=dict(source_mode="open_web"),
        ),
    )
