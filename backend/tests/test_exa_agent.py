"""Replay an Exa job with the normal durable hosted-research interface."""

import json

import pytest

from podgen.domain.errors import ContractError
from podgen.research.exa.agent import INSTRUCTIONS, Agent
from podgen.research.hosted.contracts import Approval, ExaProfile, ResearchConfig
from podgen.research.hosted.service import advance, prepare
from podgen.research.hosted.transport import Response
from tests.hosted_research_support import MemoryJournal, Provider


def response(status, *, job="agent_run_1", **kwargs):
    data = dict(id=job, object="agent_run", status=status, **kwargs)
    return Response(200, {}, json.dumps(data).encode())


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
        def unexpected(*_):
            pytest.fail("Only accepted citations can require source intake")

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

    echoed = dict(request, query="Different order") if mismatch else request
    provider = Provider(
        response("queued"),
        response("running", request=request, costDollars=dict(total=0.1)),
        response("completed", request=echoed, output={}, costDollars=dict(total=0.37)),
    )
    assert run(provider)["state"] == run(provider)["state"] == "in_progress"
    assert journal.get("agent-fee") is None
    error = "exa_agent_response_mismatch" if mismatch else "invalid_exa_structured_output"
    for _ in range(2):
        with pytest.raises(ContractError, match=error):
            run(provider)
    assert journal.get("result") is None and journal.get("exchange:3:receipt")
    if mismatch:
        assert journal.get("agent-fee") is None
    else:
        assert journal.get("agent-fee") == dict(
            contract="exa-agent-fee/1",
            receipt_ref=journal.ref("exchange:3:receipt").model_dump(mode="json"),
            cost_usd="0.37",
        )
    assert [action for action, _ in provider.calls] == ["submit", "get", "get"]


def test_receipt_already_prices_completion_at_crash_and_restores_legacy_fee(commission, monkeypatch):
    journal, request, run = commission
    provider = Provider(response("completed", request=request, costDollars=dict(total=0)))
    original = journal.exchange

    def crash(key, *args):
        ref = original(key, *args)
        if key.endswith(":receipt"):
            raise RuntimeError("crash after receipt")
        return ref

    with monkeypatch.context() as patch:
        patch.setattr(journal, "exchange", crash)
        with pytest.raises(RuntimeError, match="crash after receipt"):
            run(provider)
    receipt = journal.get("exchange:1:receipt")
    saved = journal.records.pop("agent-fee")  # Legacy archive contains only the HTTP receipt.
    assert saved["cost_usd"] == "0"
    assert saved["receipt_ref"] == journal.ref("exchange:1:receipt").model_dump(mode="json")
    with pytest.raises(ContractError, match="invalid_exa_structured_output"):
        run(provider)
    assert journal.get("agent-fee") == saved
    assert journal.get("exchange:1:receipt") == receipt and len(provider.calls) == 1


@pytest.mark.parametrize("total", [None, True, -1, "0.2", {}, float("inf")])
def test_invalid_fee_cannot_prevent_receipt_capture(commission, total):
    journal, request, run = commission
    reply = response("completed", request=request, costDollars=dict(total=total))
    with pytest.raises(ContractError, match="invalid_exa_structured_output"):
        run(Provider(reply))
    key = "exchange:1:receipt"
    assert journal.bytes(key, journal.get(key)["raw_response_blob"]) == reply.body
    assert journal.get("agent-fee") is None


@pytest.mark.parametrize("code,complete,error", [(503, True, None), (200, False, None), (200, True, "error")])
def test_untrusted_http_body_cannot_price_a_dispatch(commission, code, complete, error):
    journal, request, run = commission
    body = response("completed", request=request, costDollars=dict(total=0.37)).body
    assert run(Provider(Response(code, {}, body, complete, error)))["state"] == "outcome_unknown"
    assert journal.get("exchange:1:receipt") and journal.get("agent-fee") is None


@pytest.mark.parametrize("poll", [False, True])
def test_invalid_job_cannot_price_a_dispatch(commission, poll):
    journal, request, run = commission
    if poll:
        assert run(Provider(response("queued")))["state"] == "in_progress"
    reply = response(
        "completed", job="other_job" if poll else "../bad", request=request, costDollars=dict(total=0.2)
    )
    error = "hosted_research_provider_job_changed" if poll else "exa_agent_response_mismatch"
    with pytest.raises(ContractError, match=error):
        run(Provider(reply))
    assert journal.get(f"exchange:{2 if poll else 1}:receipt")
    assert journal.get("agent-fee") is None


def test_completed_answer_without_links_never_opens_writing_inputs(commission):
    journal, request, run = commission
    provider = Provider(
        response(
            "completed",
            request=request,
            output=dict(structured=dict(findings=[], leads=[])),
            costDollars=dict(total=0.01),
        )
    )
    assert run(provider)["state"] == "completed"
    assert journal.get("result")["cost_usd"] == 0.01
    assert len(provider.calls) == 1
