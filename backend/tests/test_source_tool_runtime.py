import json
from copy import deepcopy

import httpx2
import pytest

import podgen.runtime.editorial.accounting as accounting
from podgen.domain.errors import ContractError
from podgen.runtime.editorial.contracts import RunFailure
from podgen.runtime.editorial.invocation.gateway import ModelGateway
from podgen.runtime.models.openai_provider import OpenAIProvider
from podgen.runtime.requests.source_tool_contract import create, from_manifest
from tests.support.source_tool_runtime import call, final, setup


def test_unknown_submission_never_retries_and_reserves_output(monkeypatch):
    journal, profile, limits, corpus = setup(monkeypatch)
    sent = []

    def handler(request):
        sent.append(request)
        raise httpx2.ReadTimeout("lost acknowledgement", request=request)

    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
        gateway = ModelGateway(
            journal, lambda _: OpenAIProvider("test-secret", http_client=client), source_corpus=corpus
        )
        for _ in range(2):
            with pytest.raises(RunFailure):
                gateway.invoke(
                    journal.root.copy(),
                    profile,
                    limits=limits,
                    totals=dict(input=0, output=0),
                    guard=lambda: None,
                )
    assert len(sent) == 1 and journal.root["status"] == "outcome_unknown"
    assert accounting.usage(journal, journal.root, profile.output_limit) == dict(
        input=journal.turns[0]["input_tokens"], output=24576, known_output=0, unknown=True
    )


def test_document_contract_rejects_unknown_format_and_invalid_read_size():
    current = create()
    with pytest.raises(ContractError, match="unsupported_source_tool_contract"):
        from_manifest(
            dict(behavior_profile="production/1", source_tool_contract=dict(current, version="unknown"))
        )
    current["max_read_chars"] = True
    with pytest.raises(ContractError):
        from_manifest(dict(behavior_profile="production/1", source_tool_contract=current))


def test_budget_blocks_later_turn_before_submission_and_excludes_unsent_usage(monkeypatch):
    monkeypatch.setattr("podgen.runtime.editorial.accounting.estimate_input", lambda _: 100)
    journal, profile, limits, corpus = setup(monkeypatch)
    limits.max_total_input_tokens = 199
    sent = []

    def handler(request):
        body = json.loads(request.content)
        sent.append(body)
        return httpx2.Response(
            200,
            json=dict(
                id="resp_first",
                model=body["model"],
                metadata=body["metadata"],
                status="completed",
                output=[call(1)],
                usage=dict(input_tokens=100, output_tokens=10),
            ),
        )

    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
        gateway = ModelGateway(
            journal, lambda _: OpenAIProvider("test-secret", http_client=client), source_corpus=corpus
        )
        with pytest.raises(RunFailure, match="run_token_budget_exceeded"):
            gateway.invoke(
                journal.root.copy(),
                profile,
                limits=limits,
                totals=dict(input=0, output=0),
                guard=lambda: None,
            )
    assert len(sent) == 1
    assert accounting.usage(journal, journal.root, profile.output_limit) == dict(
        input=100, output=10, known_output=10, unknown=False
    )


@pytest.mark.parametrize(
    "output,code",
    [
        ([dict(type="message", role="assistant", content="broken")], "provider_malformed_content"),
        ([dict(type="message", role="assistant", content=[])], "provider_output_missing"),
    ],
)
def test_invalid_final_response_fails_root(monkeypatch, output, code):
    journal, profile, limits, corpus = setup(monkeypatch)

    def handler(request):
        body = json.loads(request.content)
        return httpx2.Response(
            200,
            json=dict(
                id="resp_final",
                model=body["model"],
                metadata=body["metadata"],
                status="completed",
                output=output,
                usage=dict(input_tokens=100, output_tokens=10),
            ),
        )

    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
        gateway = ModelGateway(
            journal, lambda _: OpenAIProvider("test-secret", http_client=client), source_corpus=corpus
        )
        with pytest.raises(RunFailure, match=code):
            gateway.invoke(
                journal.root.copy(),
                profile,
                limits=limits,
                totals=dict(input=0, output=0),
                guard=lambda: None,
            )
    assert journal.root["status"] in ("failed", "validation_failed")


@pytest.mark.parametrize("compact_profile", [False, True])
def test_source_search_failure_resumes_unfinished_tool_without_repaying_provider(
    monkeypatch, compact_profile
):
    from podgen.retrieval import RetrievalUnavailable

    journal, profile, limits, corpus = setup(monkeypatch)
    if compact_profile:
        from podgen.retrieval.config import COMPACT_PROFILE_V1

        journal.snapshot["source_tool_contract"]["retrieval"] = deepcopy(COMPACT_PROFILE_V1)
    requests = []
    attempts = []

    def execute(name, arguments, **options):
        attempts.append(options["read_id"])
        if len(attempts) == 1:
            raise RetrievalUnavailable("source_search_index_unavailable")
        return {"passage": {"read_id": options["read_id"], "text": "Exact original"}}

    corpus.execute = execute

    def handler(request):
        body = json.loads(request.content)
        requests.append(body)
        return httpx2.Response(
            200,
            json=dict(
                id=f"resp_{len(requests)}",
                model=body["model"],
                metadata=body["metadata"],
                status="completed",
                output=[call(1)] if len(requests) == 1 else [final()],
                usage=dict(input_tokens=100, output_tokens=10),
            ),
        )

    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
        gateway = ModelGateway(
            journal, lambda _: OpenAIProvider("test-secret", http_client=client), source_corpus=corpus
        )
        with pytest.raises(RunFailure, match="source_search_index_unavailable"):
            gateway.invoke(
                journal.root.copy(),
                profile,
                limits=limits,
                totals=dict(input=0, output=0),
                guard=lambda: None,
            )
        assert journal.root["status"] == "tool_running" and len(requests) == 1
        assert (
            gateway.invoke(
                journal.root.copy(),
                profile,
                limits=limits,
                totals=dict(input=0, output=0),
                guard=lambda: None,
            )
            == '{"answer":"done"}'
        )
    assert len(requests) == 2 and attempts == ["E1", "E1"]
