"""Temporary Terra storage uses the regular journal, model gateway and resume path."""

import json
from types import SimpleNamespace
from uuid import uuid4

import httpx2
import pytest

from podgen.domain import cost_budget
from podgen.domain.errors import Conflict
from podgen.runtime.evaluation.compiler import response_request
from podgen.runtime.evaluation.contracts import RunFailure, WritingRunCommand, command_payload
from podgen.runtime.evaluation.invocation.gateway import ModelGateway
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.evaluation.profiles import create_profile, load_profile
from podgen.runtime.evaluation.technical_recovery import resume_current
from podgen.runtime.models import reader_transport
from podgen.runtime.models.contracts import ProviderFault, WireReply
from podgen.runtime.models.openai_provider import OpenAIProvider
from tests.support.model_step_publication import run


def prepare(repo, project):
    reference = create_profile(
        repo,
        project,
        model=reader_transport.MODEL,
        context_limit=200000,
        output_limit=512,
        reasoning_effort="low",
        allow_reader_background=True,
    ).ref
    stage = "reader-review"
    profile = load_profile(repo, project, reference, stage)
    journal = EvaluationJournal(repo, project)
    command = WritingRunCommand(
        run_id=uuid4(),
        project_id=project,
        actor_id=repo.actor_id,
        case_id="background-test",
        author_ref=journal.record({"synthetic": True}, kind="user_input"),
        writer_profile_ref=reference,
        reviewer_profile_ref=reference,
    )
    version = reader_transport.pin(repo, project, stage, profile)
    assert version == reader_transport.VERSION
    manifest = dict(
        command=command_payload(command),
        stages=[stage],
        **{reader_transport.KEY: version, cost_budget.KEY: cost_budget.policy([reader_transport.MODEL])},
    )
    journal.create_run(command, manifest)
    request = response_request(
        command.run_id,
        stage,
        profile,
        {"output_language": "en", "script": "After rain, the garden is wet."},
        "Read the script and return a short verdict.",
        {
            "type": "object",
            "properties": {"verdict": {"type": "string"}},
            "required": ["verdict"],
            "additionalProperties": False,
        },
    )
    body = reader_transport.compile_body(request, stage, profile, version)
    invocation = journal.prepare(
        command.run_id, stage, body, {"profile_ref": reference.model_dump(mode="json")}
    )
    return journal, command, invocation, profile, body


@pytest.mark.parametrize("result", ["completed", "disconnected", "unbound", "expired", "unknown"])
def test_resume_never_submits_a_second_reader_generation(repo, scope, result):
    project = scope[0]
    journal, command, invocation, profile, body = prepare(repo, project)
    calls = []
    queued = dict(
        id="resp_background", status="queued", model=body["model"], metadata=body["metadata"], output=[]
    )
    final = dict(
        queued,
        status="completed",
        usage=dict(input_tokens=105, output_tokens=8),
        output=[
            dict(
                type="message",
                role="assistant",
                content=[dict(type="output_text", text='{"verdict":"keep"}')],
            )
        ],
    )

    def transport(request):
        method, path = request.method, request.url.path
        calls.append((method, path))
        if path.endswith("/input_tokens"):
            assert "background" not in json.loads(request.content)
            return httpx2.Response(200, json={"input_tokens": 100})
        if method == "POST":
            assert json.loads(request.content) == body
            assert body["background"] is True and body["store"] is False
            if result == "unknown":
                raise httpx2.ReadTimeout("Response lost before acknowledgement", request=request)
            return httpx2.Response(200, json=queued)
        if result == "expired":
            return httpx2.Response(404, json={"error": {"message": "Expired"}})
        if result == "disconnected" and calls.count((method, path)) == 1:
            raise httpx2.ReadTimeout("The first poll disconnected", request=request)
        if result == "unbound" and calls.count((method, path)) == 1:
            return httpx2.Response(200, json=dict(final, id="resp_other"))
        return httpx2.Response(200, json=final)

    with httpx2.Client(transport=httpx2.MockTransport(transport)) as client:

        def provider(_):
            return OpenAIProvider("test-only-api-key", http_client=client)

        def stop_after_ack(_):
            raise InterruptedError("worker stopped after the acknowledgement")

        def invoke(gateway, row):
            return gateway.invoke(
                row,
                profile,
                limits=command.limits,
                totals=dict(input=0, output=0),
                guard=lambda: None,
            )

        if result == "unknown":
            with pytest.raises(RunFailure, match="provider_transport_outcome_unknown"):
                invoke(ModelGateway(journal, provider), invocation)
        elif result in ("disconnected", "unbound"):
            code = "provider_transport_error" if result == "disconnected" else "provider_response_id_mismatch"
            with pytest.raises(RunFailure, match=code):
                invoke(ModelGateway(journal, provider, sleep=lambda _: None), invocation)
        else:
            with pytest.raises(InterruptedError):
                invoke(ModelGateway(journal, provider, sleep=stop_after_ack), invocation)
        reopened = EvaluationJournal(repo, project)
        row = reopened.invocation(command.run_id, "reader-review")
        assert row["status"] == ("outcome_unknown" if result == "unknown" else "waiting")
        assert row["provider_response_id"] == (None if result == "unknown" else "resp_background")

        gateway = ModelGateway(reopened, provider, sleep=lambda _: None)

        def resume():
            with reopened.lock(command.run_id):
                if result == "completed":
                    with (
                        pytest.raises(Conflict, match="evaluation_run_busy"),
                        EvaluationJournal(repo, project).lock(command.run_id),
                    ):
                        pytest.fail("A second worker took the same run")
                return resume_current(
                    reopened,
                    command,
                    gateway=gateway,
                    load_profile=lambda *_: profile,
                    guard=lambda: None,
                )

        if result in ("completed", "disconnected", "unbound"):
            resume()
            row = reopened.invocation(command.run_id, "reader-review")
            assert row["status"] == "response_completed"
            assert invoke(gateway, row) == '{"verdict":"keep"}'
            assert resume() is None
        else:
            code = "response_not_retrievable" if result == "expired" else "submission_acknowledgement_unknown"
            with pytest.raises(RunFailure, match=code):
                resume()

    assert len(reopened.attempts(command.run_id, "reader-review")) == 1
    poll_calls = {"unknown": 0, "disconnected": 2, "unbound": 2}.get(result, 1)
    assert calls == [("POST", "/v1/responses/input_tokens"), ("POST", "/v1/responses")] + poll_calls * [
        ("GET", "/v1/responses/resp_background")
    ]
    charges = reopened.execution.current_head(command.run_id)["accounting"]
    assert charges["generation_calls"] == 1 and charges["count_calls"] == 1
    if result in ("completed", "disconnected", "unbound"):
        assert charges["input_tokens"] == 105 and charges["output_tokens"] == 8
        assert charges["cost_microusd"] == 145
        assert not charges.get("uncertain_calls") and not charges.get("output_reserved")
    else:
        assert charges["uncertain_calls"] == 1 and charges["output_reserved"] == profile.output_limit
        assert charges["cost_microusd"] == 2810


@pytest.mark.parametrize(
    "usage",
    [
        dict(output_tokens=8),
        dict(
            input_tokens=105,
            output_tokens=8,
            input_tokens_details=dict(cached_tokens=100, cache_write_tokens=6),
        ),
        dict(input_tokens=105, output_tokens=8, input_tokens_details=dict(cache_write_tokens="invalid")),
    ],
)
def test_reader_keeps_cost_reservation_until_priceable_receipt(repo, scope, usage):
    journal, command, invocation, profile, body = prepare(repo, scope[0])

    def receipt(value):
        response = dict(
            id="resp_priced",
            status="completed",
            model=body["model"],
            metadata=body["metadata"],
            output=[],
            usage=value,
        )
        return WireReply(json.dumps(response).encode())

    attempted = receipt(usage)
    provider = SimpleNamespace(
        count=lambda _: WireReply(b'{"input_tokens":100}'),
        submit=lambda _, **kwargs: attempted,
    )
    run(ModelGateway(journal, lambda _: provider), invocation, profile, command.limits)
    reopened = EvaluationJournal(repo, scope[0])
    row = reopened.invocation(command.run_id, "reader-review")
    assert reopened.last_response(row) == attempted.body
    charges = reopened.execution.current_head(command.run_id)["accounting"]
    assert charges["generation_calls"] == charges["uncertain_calls"] == 1
    assert charges["cost_microusd"] == 2810

    gateway = ModelGateway(reopened, lambda _: provider)
    gateway._archive_reply(row, receipt(dict(input_tokens=105, output_tokens=8)), body)
    settled = reopened.execution.current_head(command.run_id)["accounting"]
    assert settled["cost_microusd"] == 145 and not settled.get("uncertain_calls")
    gateway._archive_reply(row, attempted, body)
    assert reopened.execution.current_head(command.run_id)["accounting"] == settled


def test_explicit_submit_rejection_releases_the_reservation(repo, scope):
    journal, command, invocation, profile, _ = prepare(repo, scope[0])

    def rejected(body, **kwargs):
        reply = WireReply(b'{"error":{"code":"credit_balance_exhausted"}}', 429)
        raise ProviderFault("provider_http_429", reply=reply)

    provider = SimpleNamespace(count=lambda _: WireReply(b'{"input_tokens":100}'), submit=rejected)
    with pytest.raises(RunFailure, match="provider_http_429"):
        run(ModelGateway(journal, lambda _: provider), invocation, profile, command.limits)
    charges = EvaluationJournal(repo, scope[0]).execution.current_head(command.run_id)["accounting"]
    assert charges["generation_calls"] == charges["rejected_calls"] == 1
    assert not any(charges.get(key) for key in ("uncertain_calls", "cost_microusd", "output_reserved"))
