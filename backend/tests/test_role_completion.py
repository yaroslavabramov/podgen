"""A rejected role and a successful provider reply are independent outcomes."""

import json
from types import SimpleNamespace

import podgen.runtime.editorial.accounting as accounting
import podgen.runtime.editorial.turns as model_turns
from podgen.runtime.editorial.invocation.gateway import ModelGateway
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.editorial.step import _reject
from podgen.runtime.editorial.turns import final_response
from podgen.runtime.models.contracts import WireReply
from tests.support.model_step_publication import run, setup
from tests.support.source_tool_runtime import final


def test_validation_failure_preserves_paid_turn_and_archives_the_rejected_reply_once(repo, scope):
    journal, root, tj, turn, phase, snapshot, manifest, profile, limits, _ = setup(repo, scope)

    def submit(body, **kwargs):
        response = dict(
            id="resp_1",
            model=body["model"],
            metadata=body["metadata"],
            status="completed",
            output=[final()],
            usage=dict(input_tokens=100, output_tokens=10),
        )
        return WireReply(json.dumps(response).encode())

    provider = SimpleNamespace(submit=submit)
    response = run(
        ModelGateway(tj, lambda _: provider),
        turn,
        profile,
        limits,
        prepared_phase=phase,
        request_snapshot=snapshot,
        manifest_snapshot=manifest,
    )
    before = journal.execution.current_head(root["run_id"])
    pending = final_response(
        journal, root, model_turns.rows(journal, root)[0], dict(input=100, known_output=10, unknown=False)
    )
    _reject(journal, root, pending, ValueError("invalid_role_output"))
    cold = WritingJournal(repo, scope[0])
    after = cold.execution.current_head(root["run_id"])
    assert after["revision"] == before["revision"] + 1
    assert after["accounting"] == before["accounting"]
    failed = cold.invocation(root["run_id"], "draft")
    assert failed["status"] == "validation_failed" and failed["output_record_id"] is None
    assert model_turns.rows(cold, failed)[0]["status"] == "response_completed"
    assert json.loads(cold.last_response(failed)) == response
    assert failed["response_record_id"] == str(cold.events(failed)[-2]["record_id"])
    assert [event["event_kind"] for event in cold.events(failed)][-2:] == [
        "provider_response",
        "output_validation_error",
    ]


def test_restart_charges_known_usage_and_reserves_only_unresolved_calls():
    completed = dict(status="response_completed", submitted=True, input_tokens=80, output_tokens=20)
    pending = dict(
        status="submitting", submitted=True, input_tokens=100, output_tokens=None, provider_response_id=None
    )
    refused = dict(pending, status="failed", failure_code="credit_refusal")
    assert accounting.summarize([completed, refused, pending], 1000) == dict(
        input=180, output=1020, known_output=20, unknown=True
    )
