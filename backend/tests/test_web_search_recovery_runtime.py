"""A captured final answer survives an older search parser failing after receipt."""

import json
from types import SimpleNamespace

import pytest

from podgen.domain.errors import Conflict
from podgen.runtime.evaluation import model_turns
from podgen.runtime.evaluation.contracts import RunFailure
from podgen.runtime.evaluation.invocation.gateway import ModelGateway
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.evaluation.search_receipt_recovery import reconcile
from podgen.runtime.models import web_search
from podgen.runtime.models.contracts import WireReply
from tests.support.model_step_publication import run, setup
from tests.support.source_tool_runtime import final


def test_reconciliation_restores_completed_turn_and_authorizes_final_response(repo, scope):
    contract = {web_search.KEY: web_search.PARTIAL}
    journal, root, tj, turn, phase, snapshot, manifest, profile, limits, _ = setup(
        repo, scope, source_tool_contract=contract
    )
    response = dict(
        id="resp_1",
        model=profile.model_revision_or_alias,
        metadata={},
        status="completed",
        output=[dict(type="web_search_call", id="ws_1", status="completed"), final()],
        usage=dict(input_tokens=100, output_tokens=10),
    )

    def submit(body, **kwargs):
        response["metadata"] = body["metadata"]
        return WireReply(json.dumps(response).encode())

    provider = SimpleNamespace(count=lambda _: WireReply(b'{"input_tokens":100}'), submit=submit)
    run(
        ModelGateway(tj, lambda _: provider),
        turn,
        profile,
        limits,
        prepared_phase=phase,
        request_snapshot=snapshot,
        manifest_snapshot=manifest,
    )
    with pytest.raises(RunFailure, match="provider_web_search_incomplete_or_invalid"):
        ModelGateway(journal, None)._fail(
            root, "provider_web_search_incomplete_or_invalid", status="validation_failed"
        )
    run_id = root["run_id"]
    before = journal.execution.current_head(run_id)["accounting"]
    saved = EvaluationJournal(repo, scope[0])
    failed = saved.invocation(run_id, root["stage"])
    event = model_turns.events(saved, failed, kinds={"provider_response"})[-1]
    mismatch = saved.publication(failed)
    mismatch.event(
        "technical_reconciliation_completed",
        data=dict(
            turn_index=0,
            provider_response_id="another_response",
            provider_response_ref=dict(record_kind="tool_execution", record_id=str(event["_record_id"])),
        ),
    )
    mismatch.transition("tool_running")
    with pytest.raises(Conflict, match="private_tool_reconciliation_mismatch"):
        mismatch.commit()
    assert saved.execution.current_head(run_id)["phase"] == "validation_failed"
    assert reconcile(saved, failed, lambda: None)["status"] == "tool_running"
    cold = EvaluationJournal(repo, scope[0])
    current = cold.invocation(run_id, root["stage"])
    assert reconcile(cold, current, lambda: None) is None
    assert model_turns.rows(cold, current)[-1]["status"] == "response_completed"
    assert cold.execution.current_head(run_id)["phase"] == "tool_running"
    publication = cold.publication(current)
    publication.event(
        "source_tools_final_response",
        reply=WireReply(json.dumps(response).encode()),
        data=dict(turn_index=0, provider_response_id=response["id"]),
    )
    publication.transition("response_completed", provider_id=response["id"])
    publication.commit()
    assert cold.execution.current_head(run_id)["accounting"] == before
    assert len(model_turns.events(cold, current, kinds={"source_web_search"})) == 1
