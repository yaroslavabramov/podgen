"""A confirmed credit refusal is retried once on resume; a rejected request is not."""

import pytest

from podgen.runtime.editorial.contracts import RunFailure
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.editorial.service import WritingService
from tests.credit_provider import CreditProvider
from tests.support.writing_evaluation import FakeProvider
from tests.support.writing_evaluation import setup_writer as setup_writer


def app(repo, loader, provider):
    return WritingService(
        repo, lambda profile: provider, materials_loader=loader, legacy_offline_transport=provider
    )


@pytest.mark.parametrize("stage", ["draft", "review", "revise"])
def test_resume_retries_a_credit_refusal_with_the_same_request(repo, setup_writer, stage):
    command, loader, _ = setup_writer
    provider = CreditProvider(FakeProvider(), stage=stage)
    runner = app(repo, loader, provider)
    with pytest.raises(RunFailure, match="provider_http_429"):
        runner.run(command)
    journal = WritingJournal(repo, command.project_id)
    original = journal.invocation(command.run_id, stage)
    saved = journal.request(original)
    result = runner.run(command)
    assert result["status"] == "completed_unaccepted"
    attempts = journal.attempts(command.run_id, stage)
    assert [row["attempt_kind"] for row in attempts] == ["role", "technical_retry"]
    assert [row["status"] for row in attempts] == ["failed", "completed"]
    retried = journal.request(attempts[1])
    assert {k: v for k, v in retried.items() if k != "metadata"} == {
        k: v for k, v in saved.items() if k != "metadata"
    }
    calls = len(provider.requests)
    assert runner.run(command) == result
    assert len(provider.requests) == calls


def test_a_rejected_request_is_not_retried(repo, setup_writer):
    command, loader, _ = setup_writer
    provider = CreditProvider(FakeProvider(), status=400, code="invalid_request")
    runner = app(repo, loader, provider)
    with pytest.raises(RunFailure):
        runner.run(command)
    with pytest.raises(RunFailure):
        runner.run(command)
    journal = WritingJournal(repo, command.project_id)
    assert len(journal.attempts(command.run_id, "review")) == 1
