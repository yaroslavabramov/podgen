"""Replay an Exa job with the normal durable hosted-research interface."""

import json

import pytest

from podgen.domain.errors import ContractError
from podgen.research.exa.agent import INSTRUCTIONS, Agent
from podgen.research.hosted.contracts import Approval, ExaProfile, ResearchConfig
from podgen.research.hosted.service import advance, prepare
from podgen.research.hosted.transport import Response
from tests.hosted_research_support import MemoryJournal, Provider


@pytest.fixture
def commission(monkeypatch):
    monkeypatch.setenv("EXA_API_KEY", "fixture")
    journal = MemoryJournal()
    config = ResearchConfig(
        run_id=journal.run_id,
        instructions=INSTRUCTIONS,
        assignment=dict(
            user_request="When did this change?",
            reason="Date the transition",
            output_language="ru",
            episode_assignment=dict(title="The clock"),
            scope=dict(source_mode="open_web"),
        ),
        profile=ExaProfile(),
    )
    manifest = prepare(journal, config)

    def run(client):
        def unexpected():
            pytest.fail("A poll or broken response should not read episode materials")

        return advance(
            journal,
            None,
            exa_factory=lambda *_: Agent(client, unexpected),
            approval_if_missing=lambda h: Approval(
                request_hash=h, reason="Offline test", accepts_variable_provider_cost=True
            ),
        )

    return journal, manifest["request"]["body"], run


def test_unknown_submit_is_not_repeated(commission):
    journal, _, run = commission
    provider = Provider(Response(None, {}, b"", False, "ReadTimeout"))
    assert run(provider)["state"] == "outcome_unknown"
    assert run(provider)["state"] == "outcome_unknown"
    assert len(provider.calls) == 1 and journal.get("result") is None


@pytest.mark.parametrize("mismatch", [False, True])
def test_bad_completion_preserves_receipt_without_publishing_or_resubmitting(commission, mismatch):
    journal, request, run = commission

    def response(status, **kwargs):
        data = dict(id="agent_run_1", object="agent_run", status=status, **kwargs)
        return Response(200, {}, json.dumps(data).encode())

    echoed = dict(request, query="Different order") if mismatch else request
    provider = Provider(
        response("queued"), response("running"), response("completed", request=echoed, output={})
    )
    assert run(provider)["state"] == run(provider)["state"] == "in_progress"
    error = "exa_agent_response_mismatch" if mismatch else "invalid_exa_structured_output"
    for _ in range(2):
        with pytest.raises(ContractError, match=error):
            run(provider)
    assert journal.get("result") is None and journal.get("exchange:3:receipt")
    assert [action for action, _ in provider.calls] == ["submit", "get", "get"]
