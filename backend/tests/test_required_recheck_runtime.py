"""The normal product cannot finalize a contradictory required-task review."""

from copy import deepcopy

import pytest
from pydantic import ValidationError

from podgen import writing_cli
from podgen.runtime.evaluation.export import export_run
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.evaluation.profiles import create_profile
from podgen.runtime.evaluation.reading_outcome import read_outcome
from tests.source_excerpt_cases import pin_before_reading_audit
from tests.support.editorial_independence import invoke
from tests.support.independent_readings import setup_review
from tests.support.own_plan import own_dataset as own_dataset
from tests.support.required_recheck_runtime import RequiredTaskProvider, contradict


@pytest.mark.parametrize(
    "invalid_from_provider", [True, False], ids=["fresh-rejection", "saved-outcome-rejection"]
)
def test_normal_cycle_rejects_open_required_task_before_false_finalization(
    own_dataset, tmp_path, monkeypatch, invalid_from_provider
):
    pin_before_reading_audit(monkeypatch)
    prefix, options, _ = setup_review(own_dataset, tmp_path, monkeypatch)
    repo, project, *_ = own_dataset
    for role, model, provider_name in (
        ("writer", "claude-opus-5-5", "anthropic"),
        ("reviewer", "gpt-6.1-terra", "openai"),
    ):
        ref = create_profile(
            repo,
            project,
            model=model,
            provider=provider_name,
            context_limit=200000,
            output_limit=24576,
            reasoning_effort="medium",
        ).ref
        options[role + "_profile"] = ref.model_dump_json()
    options["behavior_profile"] = "production/1"
    options["review_anchor_policy"] = "bounded-selection-v1"
    provider = RequiredTaskProvider(invalid_from_provider)
    monkeypatch.setattr(writing_cli, "OpenAIProvider", lambda *args, **kwargs: provider)
    monkeypatch.setattr(
        "podgen.runtime.models.anthropic_provider.AnthropicProvider", lambda *args, **kwargs: provider
    )
    assert invoke(prefix, "run", **options) == (2 if invalid_from_provider else 0)
    journal = EvaluationJournal(repo, project)
    row = journal.invocation(options["run_id"], "reader-review-1")
    if invalid_from_provider:
        assert row["status"] == "validation_failed" and row["output_record_id"] is None
        assert journal.invocation(options["run_id"], "fact-review-1") is None
        attempts = journal.attempts(options["run_id"], "reader-review-1")
        assert len(attempts) == 1 and attempts[0]["operation_kind"] == "role"
        assert [body["metadata"]["podgen_stage"] for body in provider.requests] == [
            "reader-review",
            "fact-review",
            "revise-1",
            "reader-review-1",
        ]
        assert read_outcome(journal, options["run_id"]) is None
        assert not (tmp_path / "export/final.txt").exists()
        return
    assert read_outcome(journal, options["run_id"])["status"] == "keep"
    assert journal.invocation(options["run_id"], "revise-2") is None
    requests = deepcopy(provider.requests)
    original_read = EvaluationJournal.read_many
    current = journal.output(journal.invocation(options["run_id"], "revise-1"))["output"]

    def invalid_saved_review(self, references):
        refs = tuple(references)
        records = list(original_read(self, refs))
        for i, reference in enumerate(refs):
            if reference.record_id == row["output_record_id"]:
                record = deepcopy(records[i])
                record["output"] = contradict(record["output"], current)
                records[i] = record
        return records

    # Simulate a finalized /2 record written before the validator fix. The
    # original immutable fixture is not modified in storage.
    with monkeypatch.context() as corrupt:
        # A legacy outcome predates the current validation proof. Force a new
        # validator identity so all three entry points replay the saved review.
        corrupt.setattr("podgen.runtime.evaluation.reading_validation.VERSION", "test-recertification/1")
        corrupt.setattr(EvaluationJournal, "read_many", invalid_saved_review)
        with pytest.raises(ValidationError, match="keep_has_open_task"):
            read_outcome(journal, options["run_id"])
        with pytest.raises(ValidationError, match="keep_has_open_task"):
            export_run(repo, project, options["run_id"], tmp_path / "invalid-export")
        assert invoke(prefix, "resume", run_id=options["run_id"], export_dir=tmp_path / "invalid-resume") == 2
    assert provider.requests == requests
