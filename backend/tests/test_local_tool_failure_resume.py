"""Our own tool code failing on a recorded call stops the role resumably; the model is not asked again."""

import pytest

from podgen.domain.errors import ContractError
from podgen.episodes.production.prepare import prepare
from podgen.runtime.evaluation.contracts import RunFailure
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.writing.source_tools import SourceCorpus
from tests.episode_production_support import setup_episode


def test_failed_tool_code_resumes_only_the_failed_call(repo, scope, producer, monkeypatch):
    config, runner, hosted, models, speech, fetcher = setup_episode(repo, scope, producer, monkeypatch)
    prepare(repo, scope[0], config)
    original = SourceCorpus.execute
    failed = []

    def defective(corpus, name, arguments, **options):
        if name == "read_source" and not failed:
            failed.append(name)
            raise ContractError("fixture_tool_code_defect")
        return original(corpus, name, arguments, **options)

    monkeypatch.setattr(SourceCorpus, "execute", defective)
    with pytest.raises(RunFailure, match="fixture_tool_code_defect"):
        runner.run()
    result = runner.journal.read()
    stopped = [b["metadata"]["podgen_stage"] for b in models.requests]
    journal = EvaluationJournal(repo, scope[0])
    from uuid import UUID

    run = UUID(result["progress"]["writing_run_id"])
    assert result.get("last_error_code", result.get("error_code")) in (None, "fixture_tool_code_defect")
    stage = stopped[-1]
    assert journal.invocation(run, stage)["status"] != "validation_failed"
    result = runner.run()
    assert result["status"] == "assembled", result.get("error_code")
    resumed = [b["metadata"]["podgen_stage"] for b in models.requests][len(stopped) :]
    turns = [
        (b["metadata"]["podgen_stage"], b["metadata"].get("podgen_source_turn")) for b in models.requests
    ]
    # The turn whose call failed was answered once; only later turns and stages are new.
    assert len(turns) == len(set(turns))
    assert resumed and stage in [b["metadata"]["podgen_stage"] for b in models.requests[: len(stopped)]]

