import json

import httpx2
import pytest

from podgen.runtime.models.anthropic_provider import AnthropicProvider
from podgen.runtime.models.contracts import ProviderFault
from podgen.runtime.models.messages_versions import CURRENT_API
from podgen.runtime.models.messages_wire import messages_request
from tests.messages_cases import author_request
from tests.support.messages_stream import encode, events, streamed


def test_author_request_translates_to_native_generation():
    request = author_request()
    expected = {
        "model": "claude-test",
        "system": "Write the episode.",
        "messages": [{"role": "user", "content": [{"type": "text", "text": "A short brief."}]}],
        "thinking": {"type": "adaptive"},
        "output_config": {
            "effort": "medium",
            "format": {"type": "json_schema", "schema": {"type": "object", "properties": {}}},
        },
    }
    assert messages_request(request) == dict(expected, max_tokens=256, stream=True)


def finished(request):
    return {
        "type": "message",
        "role": "assistant",
        "model": request["model"],
        "id": "msg_foo",
        "stop_reason": "end_turn",
        "usage": {
            "input_tokens": 3,
            "cache_read_input_tokens": 2,
            "cache_creation_input_tokens": 4,
            "output_tokens": 7,
        },
        "content": [{"type": "thinking", "thinking": "hidden"}, {"type": "text", "text": "script"}],
    }


def test_messages_transport_preserves_receipt_and_handles_ambiguous_failure():
    request = author_request()

    def server(req):
        assert req.headers["x-client-request-id"] == "operation"
        assert req.headers["anthropic-version"] == CURRENT_API and "anthropic-beta" not in req.headers
        return streamed(finished(request), headers={"request-id": "abc"})

    with httpx2.Client(transport=httpx2.MockTransport(server)) as client:
        provider = AnthropicProvider("private-value", http_client=client)
        reply = provider.submit(request, client_request_id="operation")
        assert json.loads(reply.body)["usage"] == {
            "input_tokens": 9,
            "output_tokens": 7,
            "input_tokens_details": {"cached_tokens": 2, "cache_write_tokens": 4},
        }
        assert json.loads(reply.body)["output"][0]["content"][0]["text"] == "script"
        assert b"hidden" not in reply.body and b"hidden" in reply.wire_response
        assert json.loads(reply.request_body) == messages_request(request) and reply.request_id == "abc"

    def timeout(req):
        raise httpx2.ReadTimeout("timeout", request=req)

    with httpx2.Client(transport=httpx2.MockTransport(timeout)) as client:
        provider = AnthropicProvider("private-value", http_client=client)
        with pytest.raises(ProviderFault) as failure:
            provider.submit(request, client_request_id="operation")
        assert failure.value.ambiguous and failure.value.reply.request_body
        assert failure.value.reply.status_code == 0 and failure.value.reply.body is None

        with pytest.raises(ProviderFault, match="provider_transport_outcome_unknown") as failure:
            provider.submit(
                dict(request, instructions="Includes private-value"), client_request_id="operation"
            )
        assert failure.value.ambiguous and failure.value.reply.redacted
        assert failure.value.reply.body is None
        assert b"[REDACTED_API_KEY]" in failure.value.reply.request_body

    def empty(_):
        return httpx2.Response(503, content=b"", headers={"request-id": "req_empty"})

    with httpx2.Client(transport=httpx2.MockTransport(empty)) as client:
        provider = AnthropicProvider("private-value", http_client=client)
        with pytest.raises(ProviderFault, match="provider_http_503") as failure:
            provider.submit(request, client_request_id="operation")
        assert failure.value.reply.body == b"" and failure.value.reply.request_id == "req_empty"


@pytest.mark.parametrize("ending", ["dropped", "closed_early", "error_event", "before_first_event"])
def test_interrupted_stream_is_an_unknown_outcome_and_keeps_what_arrived(ending):
    request = author_request()
    items = list(events(finished(request)))
    overloaded = dict(type="error", error=dict(type="overloaded_error", message="Overloaded"))
    received = {
        "dropped": items[:-3],
        "closed_early": items[:-1],
        "error_event": [*items[:-3], overloaded],
        "before_first_event": [],
    }[ending]
    calls = []

    class Body(httpx2.SyncByteStream):
        def __iter__(self):
            yield encode(received)
            if ending in ("dropped", "before_first_event"):
                raise httpx2.ReadError("connection reset")

    def server(req):
        calls.append(req)
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream", "request-id": "abc"}, stream=Body()
        )

    with httpx2.Client(transport=httpx2.MockTransport(server)) as client:
        with pytest.raises(ProviderFault) as failure:
            AnthropicProvider("private-value", http_client=client).submit(request, client_request_id="op")
    fault = failure.value
    assert len(calls) == 1 and fault.ambiguous
    assert fault.reply.status_code == 200 and fault.reply.request_id == "abc"
    assert json.loads(fault.reply.request_body) == messages_request(request)
    if ending == "error_event":
        assert fault.code == "provider_stream_error"
        assert json.loads(fault.reply.body) == overloaded
        partial = fault.reply.wire_response
    else:
        assert fault.code == "provider_transport_outcome_unknown"
        partial = fault.reply.body
    if ending == "before_first_event":
        assert partial == b""
    else:
        assert json.loads(partial)["usage"]["input_tokens"] == 3 and b"script" in partial


def test_cache_boundary_and_changing_tail_reach_native_messages():
    request = author_request()
    request["input"][0]["content"] = [
        {"type": "input_text", "text": "source passages", "prompt_cache_breakpoint": {"mode": "explicit"}},
        {"type": "input_text", "text": "current review"},
    ]
    expected = [
        {"type": "text", "text": "source passages", "cache_control": {"type": "ephemeral", "ttl": "5m"}},
        {"type": "text", "text": "current review"},
    ]
    native = messages_request(request)
    assert native["messages"] == [{"role": "user", "content": expected}]
    assert "cache_control" not in native
    request["input"][0]["content"][0]["prompt_cache_breakpoint"]["ttl"] = "12h"
    with pytest.raises(ProviderFault, match="unsupported_anthropic_cache_breakpoint"):
        messages_request(request)


def test_compaction_includes_both_billed_iterations_and_continues_with_tool_result(monkeypatch):
    from podgen.runtime.editorial.invocation.gateway import ModelGateway
    from tests.support.research_runtime import invoke
    from tests.support.source_tool_runtime import setup

    journal, profile, limits, corpus = setup(monkeypatch, provider="anthropic")
    summary = dict(type="compaction", content="Saved context", encrypted_content="opaque")
    tool = dict(type="tool_use", id="toolu_1", name="read_source", input={"ref": "S1"})
    sent = []

    def server(request):
        wire = json.loads(request.content)
        assert request.headers["anthropic-beta"] == "compact-2026-01-12"
        assert wire["context_management"]["edits"][0]["type"] == "compact_20260112"
        sent.append(wire)
        first = len(sent) == 1
        message = dict(type="message", input_tokens=200, output_tokens=10, cache_read_input_tokens=12)
        iterations = [message]
        if first:
            iterations.insert(
                0,
                dict(
                    type="compaction", input_tokens=71000, output_tokens=3000, cache_creation_input_tokens=40
                ),
            )
        else:
            assert wire["messages"][0] == dict(role="assistant", content=[summary, tool])
            assert wire["messages"][1]["content"][0]["tool_use_id"] == "toolu_1"
        return streamed(
            dict(
                id=f"msg_{len(sent)}",
                role="assistant",
                type="message",
                model=wire["model"],
                content=[summary, tool] if first else [dict(type="text", text='{"answer":"done"}')],
                stop_reason="tool_use" if first else "end_turn",
                usage=dict(input_tokens=200, output_tokens=10, iterations=iterations),
            )
        )

    with httpx2.Client(transport=httpx2.MockTransport(server)) as client:
        gateway = ModelGateway(
            journal, lambda _: AnthropicProvider("offline-key", http_client=client), source_corpus=corpus
        )
        assert invoke(gateway, journal.root, profile, limits) == '{"answer":"done"}'
    assert [(r["input_tokens"], r["output_tokens"]) for r in journal.turns] == [(71252, 3010), (212, 10)]
