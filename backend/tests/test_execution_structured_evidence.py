"""A structured tool result refers directly to the captured provider response."""

import hashlib
import json
from types import SimpleNamespace

from podgen.domain.contracts.common import RuntimeRef
from podgen.persistence.database import query
from podgen.runtime.editorial.invocation.gateway import ModelGateway
from podgen.runtime.editorial.invocation.research_continuation import structured_call, structured_requests
from podgen.runtime.editorial.invocation.research_history import ResearchHistory
from podgen.runtime.models.contracts import WireReply
from tests.support.model_step_publication import run, setup


def test_structured_result_keeps_original_response_without_a_second_decision(repo, scope):
    journal, root, tj, turn, phase, snapshot, manifest, profile, limits, _ = setup(repo, scope)
    request = dict(question="Exact missing question?", why_needed="Verify the original account.")

    def submit(body, **options):
        response = dict(
            id="resp_structured",
            model=body["model"],
            metadata=body["metadata"],
            status="completed",
            usage=dict(input_tokens=100, output_tokens=10),
            output=[
                dict(
                    type="message",
                    content=[dict(type="output_text", text=json.dumps(dict(research_requests=[request])))],
                )
            ],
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
    history = ResearchHistory(journal, root)
    from podgen.runtime.editorial import model_turns

    saved = model_turns.rows(journal, root)[0]
    reference = RuntimeRef(record_kind="tool_execution", record_id=saved["response_record_id"])
    original = journal.read(reference)
    requests = structured_requests(response, 0, history)
    assert requests == [request]
    calls = [structured_call(requests[0], 0, 0)]
    data = dict(
        turn_index=0,
        call_index=0,
        call_id=calls[0]["call_id"],
        name="request_research",
        raw_arguments=calls[0]["arguments"],
        arguments=json.loads(calls[0]["arguments"]),
        arguments_hash=hashlib.sha256(calls[0]["arguments"].encode()).hexdigest(),
        provider_response_ref=reference.model_dump(mode="json"),
    )
    phase = journal.publication(root)
    phase.event("source_tool_call", data=data)
    phase.commit()
    phase = journal.publication(root)
    result = phase.event("source_tool_result", data=dict(data, result=dict(synthetic=True)))
    phase.commit()
    assert journal.read(result)["data"]["result"] == dict(synthetic=True)
    assert journal.read(reference) == original
    assert journal.read(result)["data"]["provider_response_ref"] == reference.model_dump(mode="json")
    assert json.loads(journal.read(result)["data"]["raw_arguments"]) == json.loads(calls[0]["arguments"])
    with repo.database.read_transaction() as tx:
        assert (
            query(
                tx,
                "SELECT count(*) FROM execution_entries WHERE project_id=:p AND checkpoint_kind='structured_decision'",
                p=scope[0],
            ).scalar_one()
            == 0
        )
