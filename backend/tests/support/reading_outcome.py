"""Native offline reading outcomes, with or without the publication proof."""

from uuid import uuid4

from podgen.runtime.evaluation import reading_validation
from podgen.runtime.evaluation.contracts import WritingRunCommand
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.evaluation.reading_outcome import audit_outcome
from podgen.runtime.evaluation.service import WritingEvaluation
from tests.episode_production_support import setup_episode
from tests.research_material_cases import saved
from tests.research_material_provider import ResearchProvider


def native(repo, scope, producer, monkeypatch, *, legacy=False):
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
    if legacy:
        with monkeypatch.context() as prior:
            # Simulate the pre-proof publisher; all outputs and validation are native.
            prior.setattr(reading_validation, "certify", audit_outcome)
            result = WritingEvaluation(repo, lambda profile: provider).run(command)
    else:
        result = WritingEvaluation(repo, lambda profile: provider).run(command)
    assert result["review_status"] == "keep"
    return EvaluationJournal(repo, scope[0]), command.run_id
