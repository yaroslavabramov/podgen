"""Native run compilers and immutable previews advertise the pinned retrieval contract only."""

import json

import httpx

from podgen.runtime.editorial.invocation.gateway import ModelGateway
from podgen.runtime.models.openai_provider import OpenAIProvider
from tests.support.source_tool_runtime import final, setup


def test_search_diagnostics_are_archived_but_never_sent_to_model(monkeypatch):
    journal, profile, limits, corpus = setup(monkeypatch)
    requests = []

    def execute(name, args, **options):
        corpus.last_search_diagnostics = dict(
            retrieval_profile="fixture", ranked=[dict(secret_diagnostic_score=0.125)]
        )
        return dict(hits=[], sources={}, next_offset=None, total_hits=0)

    corpus.execute = execute

    def handler(request):
        body = json.loads(request.content)
        requests.append(body)
        assert "secret_diagnostic_score" not in json.dumps(body)
        call = dict(
            type="function_call",
            call_id="search1",
            name="search_by_meaning",
            status="completed",
            arguments=json.dumps(dict(question="Why?", within=None)),
        )
        return httpx.Response(
            200,
            json=dict(
                id=f"resp_{len(requests)}",
                model=body["model"],
                metadata=body["metadata"],
                status="completed",
                output=[call] if len(requests) == 1 else [final()],
                usage=dict(input_tokens=100, output_tokens=10),
            ),
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        gateway = ModelGateway(
            journal, lambda _: OpenAIProvider("test-secret", http_client=client), source_corpus=corpus
        )
        assert (
            gateway.invoke(
                journal.root, profile, limits=limits, totals=dict(input=0, output=0), guard=lambda: None
            )
            == '{"answer":"done"}'
        )
    assert any(event["event_kind"] == "source_search_diagnostics" for event in journal.events(journal.root))
