"""Recover only a proven refused/unsent second turn; preserve paid dialogue and evidence IDs."""

import json

import httpx2
import pytest

from podgen.runtime.editorial.contracts import RunFailure
from podgen.runtime.editorial.invocation.gateway import ModelGateway
from podgen.runtime.editorial.source_tool_trace import successful_read_passages
from podgen.runtime.editorial.usage import attempt_usage
from podgen.runtime.models.openai_provider import OpenAIProvider
from tests.support.source_tool_recovery import invoke, prepare, retry_refused


def test_second_turn_recovery_preserves_paid_history_and_evidence(monkeypatch):
    journal, profile, limits, corpus, server, handler = prepare(monkeypatch, "credit")
    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
        gateway = ModelGateway(
            journal, lambda _: OpenAIProvider("test-secret", http_client=client), source_corpus=corpus
        )
        with pytest.raises(RunFailure) as failure:
            invoke(gateway, journal.root, profile, limits)
        assert failure.value.invocation_id == journal.root["invocation_id"]
        original = journal.root.copy()
        paid = attempt_usage(journal, original, profile.output_limit)
        assert paid == dict(input=100, output=10)
        before = journal.events(original)

        child = retry_refused(journal, original)
        assert invoke(gateway, child, profile, limits, paid) == '{"answer":"done"}'
        assert journal.events(original) == before
        assert [int(body["metadata"]["podgen_source_turn"]) for body in server.sent] == [0, 1, 1, 2]
        # The retry starts with the exact saved tool reply and retained OpenAI continuation items.
        retried = server.sent[-2]
        assert json.loads(retried["input"][-1]["output"])["passage"]["read_id"] == "E1"
        assert [options["read_id"] for _, _, options in corpus.calls] == ["E1", "E2"]
        assert [receipt["read_id"] for receipt in successful_read_passages(journal, child)] == ["E1", "E2"]
        used = attempt_usage(journal, journal.roots[child["invocation_id"]], profile.output_limit)
        assert used == dict(input=450, output=20)
        # Resuming the completed model response does not resubmit or execute earlier tools.
        sent = len(server.sent)
        assert (
            invoke(gateway, journal.roots[child["invocation_id"]], profile, limits, paid)
            == '{"answer":"done"}'
        )
        assert len(server.sent) == sent and len(corpus.calls) == 2


def test_credit_retry_at_final_turn_keeps_original_turn_and_call_limits(monkeypatch):
    journal, profile, limits, corpus, server, handler = prepare(monkeypatch, "credit")
    original_handler = handler
    final_refused = False

    def refuse_final(request):
        nonlocal final_refused
        body = json.loads(request.content)
        if (
            request.url.path.endswith("/responses")
            and body["metadata"]["podgen_source_turn"] == "2"
            and not final_refused
        ):
            final_refused = True
            server.sent.append(body)
            return httpx2.Response(429, json={"error": {"code": "credit_balance_exhausted"}})
        return original_handler(request)

    with httpx2.Client(transport=httpx2.MockTransport(refuse_final)) as client:
        gateway = ModelGateway(
            journal, lambda _: OpenAIProvider("test-secret", http_client=client), source_corpus=corpus
        )
        with pytest.raises(RunFailure):
            invoke(gateway, journal.root, profile, limits)
        parent = journal.root.copy()
        child = retry_refused(journal, parent)
        with pytest.raises(RunFailure):
            invoke(gateway, child, profile, limits, attempt_usage(journal, parent, profile.output_limit))
        child = journal.roots[child["invocation_id"]].copy()
        last = retry_refused(journal, child)
        paid = {
            key: sum(attempt_usage(journal, row, profile.output_limit)[key] for row in (parent, child))
            for key in ("input", "output")
        }
        assert invoke(gateway, last, profile, limits, paid) == '{"answer":"done"}'
    assert [body["metadata"]["podgen_source_turn"] for body in server.sent] == ["0", "1", "1", "2", "2"]
    assert server.sent[-1]["tool_choice"] == "none"
    assert len(corpus.calls) == 2
    assert [receipt["read_id"] for receipt in successful_read_passages(journal, last)] == ["E1", "E2"]
    assert paid == dict(input=450, output=20)
