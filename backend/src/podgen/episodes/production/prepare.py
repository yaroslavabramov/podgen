"""Provider-free preparation validates the settings and prepares the pinned commission."""

from podgen.domain.contracts.common import ArtifactRef
from podgen.persistence.repository import Repository
from podgen.research.hosted.journal import ResearchJournal
from podgen.research.hosted.service import prepare as prepare_research
from podgen.runtime.evaluation.profiles import load_profiles
from podgen.sources.acquisition.profile import load_profile as acquisition_profile
from podgen.writing.behavior import resolve_behavior

from .contracts import ProductionConfig
from .journal import ProductionJournal
from .topic import initial_research


def validate_configuration(repo, project, config):
    config = ProductionConfig.model_validate(config)
    generation = Repository(repo.database, repo.objects, repo.actor_id, purpose="generation")
    settings = config.settings
    roles = {
        "draft": settings.writer_profile_ref,
        "fact-review": settings.reviewer_profile_ref,
        "plan": settings.planner_profile_ref,
        "plan-review": settings.plan_reviewer_profile_ref,
    }
    profiles = load_profiles(generation, project, roles)
    behavior = resolve_behavior()
    for stage, ref in roles.items():
        behavior.validate_model(stage, profiles[ref])
    acquisition_profile(repo, project, settings.acquisition.profile_ref)
    rights = settings.acquisition.rights
    repo.get_many(
        project,
        [
            ArtifactRef.model_validate(ref)
            for ref in (rights.storage_policy_ref, rights.publication_policy_ref)
        ],
    )
    if settings.duration_reference is not None:
        from .duration_reference import validate

        validate(repo, project, settings.duration_reference, settings.audio_profile.synthesis)
    return config


def prepare_research_child(journal, row):
    """Derive the child exclusively from the admitted parent, including on recovery."""
    config = ProductionConfig.model_validate(row["configuration"])
    research = initial_research(config, progress=row["progress"])
    return prepare_research(ResearchJournal(journal.repo, journal.project, research.run_id), research)


def prepare(repo, project, config):
    config = validate_configuration(repo, project, config)
    journal = ProductionJournal(repo, project, config.run_id)
    row = journal.prepare(config)
    prepare_research_child(journal, row)
    return row
