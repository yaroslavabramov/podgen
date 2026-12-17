"""Measured admission, overflow recovery and the immutable legacy cutoff."""

import json
from types import SimpleNamespace

import httpx2
import pytest

from podgen.domain.contracts.common import BlobRef
from podgen.runtime.editorial.contracts import RunFailure
from podgen.runtime.editorial.credit_recovery import authorize_credit_retry
from podgen.runtime.editorial.invocation.gateway import ModelGateway
from podgen.runtime.editorial.invocation.research_history import ResearchHistory
from podgen.runtime.models import research_window
from podgen.runtime.models.openai_provider import OpenAIProvider
from podgen.runtime.requests.source_tool_contract import bind
from tests.support.research_runtime import answer, invoke, research_setup
from tests.support.source_tool_runtime import call, final


def test_work_and_checkpoint_reservations_use_their_respective_windows():
    profile = SimpleNamespace(context_limit=200000, output_limit=24576)
    body = {"tools": [{"type": "web_search"}]}
    check = research_window.needs_checkpoint
    assert not check(body, profile, 40447, None)
    assert check(body, profile, 40448, None)
    assert not check(body, profile, 103424, research_window.MEASURED)
    assert check(body, profile, 103425, research_window.MEASURED)
    # Both responses now use the same model window.
    profile.context_limit = 128000
    assert not check(body, profile, 78848, research_window.MEASURED)
    assert check(body, profile, 78849, research_window.MEASURED)


@pytest.mark.parametrize(("oversized", "retry"), [(False, False), (True, False), (True, True)])
def test_actual_tool_result_fits_or_remains_reopenable_after_checkpoint(monkeypatch, oversized, retry):
    journal, profile, limits, corpus = research_setup(monkeypatch)
    journal.root["stage"] = "fact-review"
    journal.snapshot["stages"] = ["fact-review"]
    profile.context_limit = 200000
    body = bind(
        journal.request(journal.root), "fact-review", profile, journal.snapshot["source_tool_contract"]
    )
    journal.root["request_record_id"] = journal.store_request(body)
    sent = []

    monkeypatch.setattr(
        "podgen.runtime.editorial.wire_budget.estimate_input",
        lambda body: (
            (190000 if oversized else 42000)
            if any(item.get("type") == "function_call_output" for item in body["input"])
            else 100
        ),
    )

    def handler(request):
        payload = json.loads(request.content)
        outputs = [item for item in payload["input"] if item.get("type") == "function_call_output"]
        sent.append(payload)
        turn = int(payload["metadata"]["podgen_source_turn"])
        if turn == 0:
            return answer(payload, turn, [call(1)])
        if oversized and turn == 1:
            assert [t.get("name") for t in payload["tools"]] == ["save_working_state"]
            assert not outputs and "pending" in payload["input"][-1]["content"][0]["text"]
            if retry and len(sent) == 2:
                return httpx2.Response(429, json={"error": {"code": "credit_balance_exhausted"}})
            state = dict(
                state="Check the deferred source.",
                resume_state="Read the archived exchange.",
                receipt_ids=["E1"],
            )
            return answer(
                payload,
                turn,
                [
                    dict(
                        type="function_call",
                        status="completed",
                        call_id="save",
                        name="save_working_state",
                        arguments=json.dumps(state),
                    )
                ],
            )
        assert len(payload["tools"]) > 1
        assert bool(outputs) != oversized
        return answer(payload, turn, [final()])

    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
        gateway = ModelGateway(
            journal, lambda _: OpenAIProvider("local", http_client=client), source_corpus=corpus
        )
        root = journal.root
        if retry:
            with pytest.raises(RunFailure, match="provider_http_429"):
                invoke(gateway, root, profile, limits)
            root = authorize_credit_retry(journal, root["run_id"], root["invocation_id"], guard=lambda: None)
        assert invoke(gateway, root, profile, limits) == '{"answer":"done"}'
        initial_calls = len(sent)
        root["status"] = "tool_running"
        assert invoke(gateway, root, profile, limits) == '{"answer":"done"}'
        assert len(sent) == initial_calls == 2 + int(oversized) + int(retry)
    if oversized:
        history = ResearchHistory(journal, root)
        segment = history.latest("source_context_segment")
        ref = history.references["source_context_segment"][-1]
        saved = json.loads(
            journal.read_blob(ref, BlobRef.model_validate(segment["data"]["conversation_blob"]))
        )
        assert any(item.get("type") == "function_call_output" and "E1" in item["output"] for item in saved)


@pytest.mark.parametrize("refusals", [1, 3])
def test_a_refused_state_save_is_returned_to_the_model_a_bounded_number_of_times(monkeypatch, refusals):
    journal, profile, limits, corpus = research_setup(monkeypatch)
    journal.root["stage"] = "fact-review"
    journal.snapshot["stages"] = ["fact-review"]
    profile.context_limit = 200000
    body = bind(
        journal.request(journal.root), "fact-review", profile, journal.snapshot["source_tool_contract"]
    )
    journal.root["request_record_id"] = journal.store_request(body)
    sent = []

    def save(payload, turn, resume_state):
        state = dict(state="Notes so far.", resume_state=resume_state, receipt_ids=["E1"])
        item = dict(
            type="function_call",
            status="completed",
            call_id=f"save{turn}",
            name="save_working_state",
            arguments=json.dumps(state),
        )
        return answer(payload, turn, [item])

    monkeypatch.setattr(
        "podgen.runtime.editorial.wire_budget.estimate_input",
        lambda body: (
            160000 if any(item.get("type") == "function_call_output" for item in body["input"]) else 100
        ),
    )

    def handler(request):
        payload = json.loads(request.content)
        outputs = [item for item in payload["input"] if item.get("type") == "function_call_output"]
        sent.append(payload)
        turn = int(payload["metadata"]["podgen_source_turn"])
        if turn == 0:
            return answer(payload, turn, [call(1)])
        if turn <= refusals:
            assert [t.get("name") for t in payload["tools"]] == ["save_working_state"]
            if turn > 1:  # the model is shown why its previous save was refused
                assert "invalid_working_state_or_receipt" in json.dumps(outputs[-1]["output"])
            return save(payload, turn, "")
        if turn == refusals + 1:
            assert [t.get("name") for t in payload["tools"]] == ["save_working_state"]
            assert "invalid_working_state_or_receipt" in json.dumps(outputs[-1]["output"])
            return save(payload, turn, "Continue from the first source.")
        assert len(payload["tools"]) > 1 and not outputs
        return answer(payload, turn, [final()])

    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
        gateway = ModelGateway(
            journal, lambda _: OpenAIProvider("local", http_client=client), source_corpus=corpus
        )
        root = journal.root
        if refusals == 1:
            assert invoke(gateway, root, profile, limits) == '{"answer":"done"}'
            assert len(sent) == 4  # read, refused save, accepted save, answer in a fresh window
        else:
            with pytest.raises(RunFailure, match="research_context_checkpoint_invalid"):
                invoke(gateway, root, profile, limits)
            assert len(sent) == 4  # read and three refused saves; a fourth is not requested
        # Replaying the role repeats neither the paid turns nor the decision.
        root["status"] = "tool_running"
        if refusals == 1:
            assert invoke(gateway, root, profile, limits) == '{"answer":"done"}'
        else:
            with pytest.raises(RunFailure, match="research_context_checkpoint_invalid"):
                invoke(gateway, root, profile, limits)
        assert len(sent) == 4
