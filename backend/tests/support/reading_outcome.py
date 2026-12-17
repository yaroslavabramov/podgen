"""Native offline reading outcomes."""

from uuid import uuid4

from podgen.runtime.editorial.contracts import WritingRunCommand
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.editorial.service import WritingService
from tests.episode_production_support import setup_episode
from tests.research_material_cases import saved
from tests.research_material_provider import ResearchProvider


def native(repo, scope, producer, monkeypatch):
    config, *_ = setup_episode(repo, scope, producer, monkeypatch)
    shared, *_ = saved(repo, scope, producer, monkeypatch)
    settings = config.settings
    command = WritingRunCommand(
        run_id=uuid4(),
        project_id=scope[0],
        actor_id=repo.actor_id,
        case_id="hosted-case",
        author_ref=shared,
        writer_profile_ref=settings.writer_profile_ref,
        reviewer_profile_ref=settings.reviewer_profile_ref,
        planner_profile_ref=settings.planner_profile_ref,
        plan_reviewer_profile_ref=settings.plan_reviewer_profile_ref,
        plan_mode="own-plan",
    )
    provider = ResearchProvider()
    result = WritingService(repo, lambda profile: provider).run(command)
    assert result["review_status"] == "keep"
    return WritingJournal(repo, scope[0]), command.run_id
