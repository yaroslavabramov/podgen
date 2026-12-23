"""Complete local provider/tool/resume/semantic cycle through the public facade."""

import json
from types import SimpleNamespace
from uuid import uuid5

import pytest

from podgen.domain.contracts.common import RuntimeRef
from podgen.runtime.editorial.invocation.edits import changes
from podgen.runtime.editorial.invocation.gateway import ModelGateway
from podgen.runtime.editorial.invocation.research import ResearchHistory
from podgen.runtime.editorial.invocation.tools import execute_tool
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.models.contracts import WireReply
from podgen.writing.revision.document import ScriptDocument
from tests.support.model_step_publication import run, setup


@pytest.mark.parametrize("structured", [False, True])
def test_full_private_submit_tool_cold_resume_and_semantic_completion(repo, scope, structured):
    journal, root, tj, turn, phase, snapshot, manifest, profile, limits, history = setup(repo, scope)
    calls = dict(submit=0, tool=0)
    call = dict(type="function_call", call_id="call_exact", name="read_source", arguments='{"ref":"S1"}')

    output = [call]
    if structured:
        from podgen.runtime.editorial.invocation.research import structured_call

        request = dict(question="SYNTHETIC exact source question", why_needed="Verify the original account")
        call = structured_call(request, 0, 0)
        output = [
            dict(
                type="message",
                content=[dict(type="output_text", text=json.dumps(dict(research_requests=[request])))],
            )
        ]

    def submit(body, **options):
        calls["submit"] += 1
        return WireReply(
            json.dumps(
                dict(
                    id="resp_private_cycle",
                    model=body["model"],
                    metadata=body["metadata"],
                    status="completed",
                    output=output,
                    usage=dict(
                        input_tokens=100, output_tokens=10, input_tokens_details=dict(cached_tokens=40)
                    ),
                )
            ).encode()
        )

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
    assert response["output"] == output

    class Corpus:
        def execute(self, name, arguments, **options):
            calls["tool"] += 1
            return dict(text="SYNTHETIC complete result", read_id=options["read_id"])

    corpus = Corpus()
    from podgen.runtime.requests.source_tool_contract import create

    contract = (
        create()
        if not structured
        else dict(definitions=[dict(name=call["name"], parameters=dict(type="object"))])
    )
    import podgen.runtime.editorial.turns as model_turns

    step = model_turns.rows(journal, root)[0]
    result = execute_tool(journal, root, corpus, contract, call, 0, step, lambda: None, history)
    fresh = WritingJournal(repo, scope[0])
    restored = fresh.invocation(root["run_id"], "draft")
    replayed = execute_tool(
        fresh, restored, corpus, contract, call, 0, step, lambda: None, ResearchHistory(fresh, restored)
    )
    assert replayed == result and calls == dict(submit=1, tool=1)
    from podgen.runtime.editorial.turns import rows

    assert rows(fresh, restored)[0]["status"] == "response_completed"
    payload = dict(
        contract="writing-output/1",
        run_id=str(root["run_id"]),
        stage="draft",
        invocation_id=str(root["invocation_id"]),
        request_ref=RuntimeRef(record_kind="tool_execution", record_id=root["request_record_id"]).model_dump(
            mode="json"
        ),
        output=dict(text="SYNTHETIC final story"),
    )
    reference = fresh.record(payload, record_id=uuid5(root["invocation_id"], "output"))
    saved = fresh.invocation(root["run_id"], "draft")
    assert saved["status"] == "completed" and fresh.output(saved) == payload
    assert fresh.transition(restored, "completed", output_ref=reference)["status"] == "completed"
    from podgen.persistence.private_journal.state import head as summary

    head = summary(repo, scope[0], root["run_id"])
    assert head["accounting"] == dict(
        uncertain_calls=0,
        generation_calls=1,
        input_tokens=100,
        output_tokens=10,
        output_reserved=0,
        cached_input_tokens=40,
    )


def test_long_revision_restores_every_edit_in_order_after_reopening(repo, scope):
    journal, root, *_ = setup(repo, scope)
    script = dict(utterances=[dict(speaker="A", text="Version 0.")])
    working = ScriptDocument(script)
    for start in range(0, 70, 10):
        phase = journal.publication(root)
        for i in range(start, start + 10):
            args = dict(index=0, quote=str(i), replacement=str(i + 1))
            phase.event(
                "source_tool_result",
                data=dict(
                    name="replace_text",
                    arguments=args,
                    call_index=i,
                    result=working.execute("replace_text", args),
                ),
            )
        phase.commit()

    restored = ScriptDocument(script)
    restored.replay(changes(WritingJournal(repo, scope[0]), root))
    assert restored.version == 70
    assert restored.script()["utterances"][0]["text"] == "Version 70."


def test_legacy_literal_execution_locator_is_never_decoded(repo, scope):
    journal = WritingJournal(repo, scope[0])
    payload = {"literal": {"$podgen_execution_ref": {"old": "SYNTHETIC literal data"}}}
    ref = journal.record(payload, kind="user_input")
    assert journal.read(ref) == payload


def test_usage_overflow_keeps_raw_receipt_and_blocks_same_process_resume(repo, scope):
    from uuid import uuid4

    from podgen.domain.contracts.common import BlobRef
    from podgen.persistence.database import query
    from podgen.runtime.editorial.contracts import RunFailure

    journal, root, tj, _, _, snapshot, manifest, profile, limits, _ = setup(repo, scope)
    maximum = 2**63 - 1
    with repo.database.transaction() as tx:
        query(
            tx,
            "INSERT INTO writing_usage VALUES(:p,:r,:op,jsonb_build_object('input_tokens',CAST(:amount AS bigint)))",
            p=scope[0],
            r=root["run_id"],
            op=uuid4(),
            amount=maximum - 200,
        )
    turn, phase, request_snapshot = tj.stage_prepare(snapshot[0])
    sent = []
    raw = None

    def submit(body, **options):
        nonlocal raw
        sent.append(body)
        raw = json.dumps(
            dict(
                id="resp_overflow",
                model=body["model"],
                metadata=body["metadata"],
                status="completed",
                output=[],
                usage=dict(input_tokens=300, output_tokens=10),
            )
        ).encode()
        return WireReply(raw)

    provider = SimpleNamespace(submit=submit)
    gateway = ModelGateway(tj, lambda _: provider)
    limits.max_total_input_tokens = maximum
    options = dict(
        limits=limits,
        totals=dict(input=maximum - 200, output=0),
        guard=lambda: None,
        full_response=True,
        request_snapshot=request_snapshot,
        manifest_snapshot=manifest,
    )
    with pytest.raises(RunFailure, match="run_token_usage_overflow"):
        gateway.invoke_once(turn, profile, prepared_phase=phase, **options)
    cached, _, _ = tj.stage_prepare(snapshot[0])
    assert cached["status"] == "validation_failed"
    with pytest.raises(RunFailure, match="requires_new_attempt"):
        gateway.invoke_once(cached, profile, **options)
    assert len(sent) == 1
    receipt = next(row for row in journal.events(root) if row["event_kind"] == "provider_response")
    reference = RuntimeRef(record_kind="tool_execution", record_id=receipt["record_id"])
    record = journal.read(reference)
    assert journal.read_blob(reference, BlobRef.model_validate(record["response_blob"])) == raw
