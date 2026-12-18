"""Native tool handoffs and terminal author/reviewer requests retain exact plans and paid work."""

from uuid import UUID

import pytest

from podgen.domain.canonical import digest
from podgen.episodes.production.prepare import prepare
from podgen.episodes.production.progress import EpisodeProgress
from podgen.research.hosted.journal import ResearchJournal
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.editorial.reusable_plan import export_plan_ref
from tests.episode_production_support import setup_episode
from tests.hosted_research_support import Provider, response
from tests.support.episode_material_continuation import (
    QUESTION,
    MaterialProvider,
    completed,
)


@pytest.mark.parametrize("stage", ["draft", "revise-1", "fact-review", "fact-review-1"])
def test_terminal_material_continuation_reuses_accepted_plan_and_bounded_revision_allowance(
    repo, scope, producer, monkeypatch, stage
):
    config, runner, _, _, speech, _ = setup_episode(repo, scope, producer, monkeypatch)
    if stage.startswith("fact-review"):
        # Exercise a persisted terminal review outcome, as retained older runs
        # produce. Current tool handoffs have their separate native-path test.
        monkeypatch.setattr(
            "podgen.runtime.editorial.invocation.research_tool_gateway.structured_requests", lambda *args: []
        )
        from podgen.research.materials.orders import KEY

        create = WritingJournal.create_run

        def legacy_manifest(self, command, manifest):
            manifest = dict(manifest)
            manifest.pop(KEY, None)
            return create(self, command, manifest)

        monkeypatch.setattr(WritingJournal, "create_run", legacy_manifest)
    models = MaterialProvider(stage)
    runner.writer.provider_factory = lambda _: models
    hosted = Provider(completed(), response(), completed())
    runner.research_provider = hosted
    prepare(repo, scope[0], config)
    waiting = runner.run(wait=False)
    assert waiting["phase"] == "terminal_materials" and waiting["status"] == "waiting"
    progress = waiting["progress"]
    parent = UUID(progress["writing_run_id"])
    journal = WritingJournal(repo, scope[0])
    original = digest(journal.manifest(parent))
    plan_ref = export_plan_ref(journal, parent)
    original_script = progress["continuation_script_ref"]
    if stage == "draft":
        assert original_script is None
    else:
        assert original_script is not None
    assert not speech.calls and len(progress["research_jobs"]) == 2
    child = ResearchJournal(repo, scope[0], UUID(progress["research_jobs"][1]))
    assignment = child.get("manifest")["config"]["assignment"]["user_request"]
    assert QUESTION["question"] in assignment
    if stage.startswith("fact-review"):
        assert "Which source dates the trial?" in assignment
    before = len(models.requests)
    result = runner.run()
    assert result["status"] == "assembled"
    continuation = EpisodeProgress(result["progress"]).pending_command()
    assert continuation.material_parent_run_id == parent
    assert continuation.plan_mode == "fixed-plan" and continuation.fixed_plan_input_ref == plan_ref
    assert (
        continuation.initial_script_ref is None
        if original_script is None
        else continuation.initial_script_ref.model_dump(mode="json") == original_script
    )
    assert continuation.max_script_revisions == (1 if stage == "fact-review-1" else 2)
    assert digest(journal.manifest(parent)) == original
    assert len(result["progress"]["research_jobs"]) == 2
    assert [name for name, _ in hosted.calls] == ["submit", "submit", "get"]
    continued_stages = [body["metadata"]["podgen_stage"] for body in models.requests[before:]]
    assert not any(name.startswith("plan") for name in continued_stages)
    assert ("draft" in continued_stages) == (stage == "draft")
    assert result["progress"]["revisions_used"] == (2 if stage == "fact-review-1" else 1)
