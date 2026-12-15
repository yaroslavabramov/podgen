"""Count fault capture and SHA protection through the normal model gateway."""

import httpx2
import pytest

from podgen.domain.contracts.common import BlobRef, RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.persistence.repository import Repository
from podgen.runtime.evaluation.contracts import RunFailure
from podgen.runtime.evaluation.invocation.gateway import ModelGateway
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.models.openai_provider import OpenAIProvider
from tests.factories import Factory
from tests.support.model_step_publication import run, setup


@pytest.mark.parametrize("http_status", [None, 503], ids=["no-response", "empty-response"])
def test_count_fault_only_protects_received_response_bytes(repo, scope, producer, http_status):
    journal, root, turn_journal, turn, phase, snapshot, manifest, profile, limits, _ = setup(repo, scope)
    project = scope[0]
    factory = Factory(repo, *scope, producer)
    factory.setup()
    source, source_blob = factory.source("")
    public = Repository(repo.database, repo.objects, repo.actor_id, purpose="generation")
    assert public.read_blob(project, source.ref, source_blob) == b""

    requests = []

    def transport(request):
        assert request.url.path == "/v1/responses/input_tokens"
        requests.append(request.content)
        if http_status is None:
            raise httpx2.ReadTimeout("Count interrupted", request=request)
        return httpx2.Response(http_status, content=b"", headers={"x-request-id": "req_empty"})

    code = "provider_transport_error" if http_status is None else "provider_http_503"
    with httpx2.Client(transport=httpx2.MockTransport(transport)) as client:
        provider = OpenAIProvider("test-only-api-key", http_client=client)
        with pytest.raises(RunFailure, match=code):
            run(
                ModelGateway(turn_journal, lambda _: provider),
                turn,
                profile,
                limits,
                prepared_phase=phase,
                request_snapshot=snapshot,
                manifest_snapshot=manifest,
            )

    reopened = EvaluationJournal(repo, project)
    events = reopened.events(root)
    assert [event["event_kind"] for event in events] == [
        "source_context_plan",
        "count_intent",
        "provider_error",
    ]
    reference = RuntimeRef(record_kind="tool_execution", record_id=events[-1]["record_id"])
    record = reopened.read(reference)
    wire = BlobRef.model_validate(record["wire_request_blob"])
    assert requests == [reopened.read_blob(reference, wire)]
    assert record["data"]["operation"] == "count" and record["data"]["ambiguous"] is False
    assert record["provider_http_status"] == (http_status or 0)
    if http_status is None:
        assert public.read_blob(project, source.ref, source_blob) == b""
        assert "response_blob" not in record and "wire_response_blob" not in record
    else:
        assert record["provider_request_id"] == "req_empty"
        received = BlobRef.model_validate(record["response_blob"])
        assert received.sha256 == source_blob.sha256
        assert reopened.read_blob(reference, received) == b""
        with pytest.raises(AccessDenied):
            public.read_blob(project, source.ref, source_blob)
