"""A rejected role and a successful provider reply are independent outcomes."""

import json
from types import SimpleNamespace

from podgen.runtime.evaluation import model_turns
from podgen.runtime.evaluation.invocation.gateway import ModelGateway
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.evaluation.journal_completion import StageCompletion, final_response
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

    provider = SimpleNamespace(count=lambda _: WireReply(b'{"input_tokens":100}'), submit=submit)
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
    result = StageCompletion(journal, root)
    result.response = final_response(
        journal, root, turn, response, {}, dict(input=100, known_output=10, unknown=False)
    )
    result.reject(code="invalid_role_output")
    cold = EvaluationJournal(repo, scope[0])
    after = cold.execution.current_head(root["run_id"])
    assert after["revision"] == before["revision"] + 1
    assert after["accounting"] == before["accounting"]
    failed = cold.invocation(root["run_id"], "draft")
    assert failed["status"] == "validation_failed" and failed["output_record_id"] is None
    assert model_turns.rows(cold, failed)[0]["status"] == "response_completed"
    assert json.loads(cold.last_response(failed))["id"] == response["id"]
    assert [event["event_kind"] for event in cold.events(failed)][-2:] == [
        "source_tools_final_response",
        "output_validation_error",
    ]
