"""Real SDK wire over durable research windows; no provider network calls."""

import json
from types import SimpleNamespace

import httpx2
import pytest

from podgen.runtime.editorial.accounting import attempt_usage
from podgen.runtime.editorial.attempts import failed_request, successful_read_passages
from podgen.runtime.editorial.contracts import RunFailure
from podgen.runtime.editorial.invocation.gateway import ModelGateway
from podgen.runtime.models.openai_provider import OpenAIProvider
from tests.support.research_runtime import answer, invoke, research_setup
from tests.support.source_tool_recovery import retry_refused
from tests.support.source_tool_runtime import call, final


def test_reading_exceeds_old_turn_and_call_limits_and_recovers_final_publication(monkeypatch):
    journal, profile, limits, corpus = research_setup(monkeypatch)
    sent = []

    def handler(request):
        body = json.loads(request.content)
        sent.append(body)
        turn = int(body["metadata"]["podgen_source_turn"])
        assert body["tool_choice"] == "auto"
        return answer(body, turn, [call(turn + 1)] if turn < 26 else [final()])

    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
        gateway = ModelGateway(
            journal, lambda _: OpenAIProvider("local", http_client=client), source_corpus=corpus
        )
        reply = gateway.call(
            journal.root.copy(),
            profile,
            limits=limits,
            totals=dict(input=0, output=0),
            guard=lambda: None,
        )
        assert reply.text == '{"answer":"done"}'
        assert len(corpus.calls) == 26 and len(sent) == 27
        # Lose the pending role publication, keeping the committed provider reply.
        assert journal.root["status"] == "tool_running" and "response_record_id" not in journal.root
        assert invoke(gateway, journal.root, profile, limits) == '{"answer":"done"}'
        assert journal.root["status"] == "response_completed"
        assert len(sent) == 27 and len(corpus.calls) == 26


@pytest.mark.parametrize("restricted_budget", [False, True])
def test_opaque_items_travel_intact_and_reserve_spend_without_filling_context(monkeypatch, restricted_budget):
    journal, profile, limits, corpus = research_setup(monkeypatch)
    profile.context_limit = 200000
    if restricted_budget:
        limits.max_total_input_tokens = 140000
    opaque = dict(type="reasoning", id="rs_exact", summary=[], encrypted_content="a1b2" * 50000)

    def handler(request):
        body = json.loads(request.content)
        turn = int(body["metadata"]["podgen_source_turn"])
        tools = [tool["name"] for tool in body["tools"]]
        if turn == 0:
            return answer(body, turn, [opaque, call(1)], input_tokens=74000)
        if turn == 1:
            assert not restricted_budget
            assert opaque in body["input"] and "read_source" in tools
            return answer(body, turn, [call(2)], input_tokens=112430)
        assert turn == 2 and opaque in body["input"] and "read_source" in tools
        return answer(body, turn, [final()])

    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
        gateway = ModelGateway(
            journal, lambda _: OpenAIProvider("local", http_client=client), source_corpus=corpus
        )
        if restricted_budget:
            with pytest.raises(RunFailure, match="run_token_budget_exceeded"):
                invoke(gateway, journal.root, profile, limits)
            assert len(corpus.calls) == 1
            return
        assert invoke(gateway, journal.root, profile, limits) == '{"answer":"done"}'
        assert len(corpus.calls) == 2


def test_followup_uses_measured_input_instead_of_counting_encrypted_history_again(monkeypatch):
    journal, profile, limits, corpus = research_setup(monkeypatch)
    profile.context_limit = 200000
    limits.max_total_input_tokens = 195000
    compacted = dict(type="compaction", id="cmp_saved", encrypted_content="a1b2" * 15000)
    sent = []

    def handler(request):
        body = json.loads(request.content)
        turn = len(sent)
        sent.append(turn)
        if turn == 0:
            return answer(body, turn, [compacted, call(1)], input_tokens=109309)
        assert body["input"][0] == compacted
        if turn == 1:
            return answer(body, turn, [call(2)], input_tokens=32229)
        return answer(body, turn, [final()], input_tokens=32330)

    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
        gateway = ModelGateway(
            journal, lambda _: OpenAIProvider("local", http_client=client), source_corpus=corpus
        )
        assert invoke(gateway, journal.root, profile, limits) == '{"answer":"done"}'
    assert sent == [0, 1, 2]


def test_missing_compaction_content_stops_before_next_paid_call(monkeypatch):
    journal, profile, limits, corpus = research_setup(monkeypatch)

    def handler(request):
        body = json.loads(request.content)
        return answer(body, 0, [dict(type="compaction", id="cmp_bad"), call(1)])

    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
        gateway = ModelGateway(
            journal, lambda _: OpenAIProvider("local", http_client=client), source_corpus=corpus
        )
        with pytest.raises(RunFailure, match="provider_invalid_compaction"):
            invoke(gateway, journal.root, profile, limits)
    assert not corpus.calls


@pytest.mark.parametrize("compact_at", [None, 0, 1])
def test_credit_retry_after_two_reads_preserves_exact_failed_request_and_receipts(monkeypatch, compact_at):
    journal, profile, limits, corpus = research_setup(monkeypatch)
    sent = []
    refused = False
    reservations = []

    def handler(request):
        nonlocal refused
        body = json.loads(request.content)
        sent.append(body)
        turn = int(body["metadata"]["podgen_source_turn"])
        if turn == 2:
            reservations.append(journal.turns[-1]["input_tokens"])
        if turn == 2 and not refused:
            refused = True
            return httpx2.Response(429, json={"error": {"code": "credit_balance_exhausted"}})
        if turn == compact_at:
            return answer(
                body, len(sent), [dict(type="compaction", encrypted_content="opaque"), call(turn + 1)]
            )
        return answer(body, len(sent), [call(turn + 1)] if turn < 3 else [final()])

    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
        gateway = ModelGateway(
            journal, lambda _: OpenAIProvider("local", http_client=client), source_corpus=corpus
        )
        with pytest.raises(RunFailure):
            invoke(gateway, journal.root, profile, limits)
        parent = journal.root.copy()
        paid = attempt_usage(journal, parent, profile.output_limit)
        assert paid == dict(input=200, output=20)
        child = retry_refused(journal, parent)
        assert invoke(gateway, child, profile, limits, totals=paid) == '{"answer":"done"}'
    assert [int(body["metadata"]["podgen_source_turn"]) for body in sent] == [0, 1, 2, 2, 3]
    assert reservations[0] == reservations[1] > 0
    if compact_at is not None:
        assert sent[2]["input"][0]["type"] == "compaction"
    assert {k: v for k, v in sent[2].items() if k != "metadata"} == {
        k: v for k, v in sent[3].items() if k != "metadata"
    }
    assert [options["read_id"] for _, _, options in corpus.calls] == ["E1", "E2", "E3"]
    assert [row["read_id"] for row in successful_read_passages(journal, child)] == ["E1", "E2", "E3"]


def test_real_model_window_allows_more_than_old_token_and_byte_limits(monkeypatch):
    journal, profile, limits, corpus = research_setup(monkeypatch)
    body = journal.request(journal.root)
    body["instructions"] = "Exact full instruction. " * 16000
    journal.root["request_record_id"] = journal.store_request(body)
    journal.records[journal.root["request_record_id"]]["context"] = {
        "role_input_contract": "editorial-role-packets/1"
    }
    journal.snapshot["input_contract"] = "editorial-role-packets/1"
    sent = []

    def handler(request):
        native = json.loads(request.content)
        sent.append(native)
        return answer(native, 0, [final()])

    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
        gateway = ModelGateway(
            journal, lambda _: OpenAIProvider("local", http_client=client), source_corpus=corpus
        )
        assert invoke(gateway, journal.root, profile, limits) == '{"answer":"done"}'
    assert sent[0]["instructions"] == body["instructions"] and len(body["instructions"].encode()) > 256 * 1024


def test_pending_material_request_resumes_the_same_paid_response(monkeypatch):
    from podgen.sources.material_requests import MaterialResolution

    journal, profile, limits, corpus = research_setup(monkeypatch)
    corpus._materials = SimpleNamespace(runtime_admissions=[])
    corpus.refresh = lambda: None
    operations, sent = [], []

    class Resolver:
        pending = True

        def restore(self, **kwargs):
            return ()

        def resolve(self, name, args, **kwargs):
            operations.append(kwargs["operation_id"])
            return MaterialResolution(
                dict(status="pending", handoff_ref={"saved": True})
                if self.pending
                else dict(status="resolved", source_id="S1")
            )

    resolver = Resolver()
    corpus.material_resolver = resolver

    def handler(request):
        body = json.loads(request.content)
        sent.append(body)
        output = (
            [
                dict(
                    type="function_call",
                    call_id="need_document",
                    name="request_source",
                    status="completed",
                    arguments=json.dumps(dict(source_id="S1", url=None, reason="Exact unresolved date.")),
                )
            ]
            if len(sent) == 1
            else [final()]
        )
        return answer(body, len(sent), output)

    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
        gateway = ModelGateway(
            journal, lambda _: OpenAIProvider("local", http_client=client), source_corpus=corpus
        )
        with pytest.raises(RunFailure, match="source_material_handoff_pending"):
            invoke(gateway, journal.root, profile, limits)
        assert len(sent) == 1 and not journal.root.get("response_record_id")
        resolver.pending = False
        assert invoke(gateway, journal.root, profile, limits) == '{"answer":"done"}'
    assert len(sent) == 2 and len(operations) == 2 and len(set(operations)) == 1


def test_real_database_operational_retry_keeps_parent_receipts_and_exact_request(repo, scope):
    from uuid import uuid4

    from podgen.runtime.editorial.contracts import WritingRunCommand, command_payload
    from podgen.runtime.editorial.journal import WritingJournal
    from podgen.runtime.editorial.profiles import create_profile

    local = pytest.MonkeyPatch()
    memory, profile, limits, corpus = research_setup(local)
    local.undo()  # use the real SQL model-turn projection, not the unit-test adapter
    journal = WritingJournal(repo, scope[0])
    ref = create_profile(repo, scope[0], model="gpt-6.1-sol", context_limit=100000).ref
    author = journal.record(dict(contract="runtime-test-material/1"), kind="user_input")
    command = WritingRunCommand(
        run_id=uuid4(),
        project_id=scope[0],
        actor_id=repo.actor_id,
        case_id="runtime",
        author_ref=author,
        writer_profile_ref=ref,
        reviewer_profile_ref=ref,
    )
    manifest = dict(memory.snapshot, command=command_payload(command), stages=["draft"])
    journal.create_run(command, manifest)
    body = memory.request(memory.root)
    root = journal.prepare(command.run_id, "draft", body, {"profile_ref": ref.model_dump(mode="json")})
    sent = []
    failed = False

    def handler(request):
        nonlocal failed
        native = json.loads(request.content)
        sent.append(native)
        turn = int(native["metadata"]["podgen_source_turn"])
        if turn == 2 and not failed:
            failed = True
            return httpx2.Response(429, json={"error": {"code": "credit_balance_exhausted"}})
        if turn < 2:
            output = [
                dict(type="reasoning", id=f"rs_{turn}", summary=[], encrypted_content=f"opaque_{turn}"),
                call(turn + 1),
            ]
        else:
            output = [final()]
        return answer(native, len(sent), output)

    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
        gateway = ModelGateway(
            journal, lambda _: OpenAIProvider("local", http_client=client), source_corpus=corpus
        )
        with pytest.raises(RunFailure):
            invoke(gateway, root, profile, limits)
        parent = journal.invocation(command.run_id, "draft")
        paid = attempt_usage(journal, parent, profile.output_limit)
        reserved = failed_request(journal, parent)["input_tokens"]
        limits.max_total_input_tokens = paid["input"] + reserved
        child = retry_refused(journal, parent)
        # Lose all in-process state. Only the exact original reservation fits.
        journal = WritingJournal(repo, scope[0])
        gateway = ModelGateway(
            journal, lambda _: OpenAIProvider("local", http_client=client), source_corpus=corpus
        )
        from podgen.runtime.models.responses_wire import responses_request

        retried_request = responses_request(journal.request(child))
        assert invoke(gateway, child, profile, limits, totals=paid) == '{"answer":"done"}'
        assert {k: v for k, v in sent[-1].items() if k != "metadata"} == {
            k: v for k, v in retried_request.items() if k != "metadata"
        }
        completed = journal.invocation(command.run_id, "draft")
        before = len(sent)
        assert invoke(gateway, completed, profile, limits, totals=paid) == '{"answer":"done"}'
        assert len(sent) == before
    expected = ["E1", "E2"]
    assert [options["read_id"] for _, _, options in corpus.calls] == expected
    assert [row["read_id"] for row in successful_read_passages(journal, child)] == expected
    accounting = journal.execution.current_head(command.run_id)["accounting"]
    assert accounting.get("uncertain_calls", 0) == 0


def test_optional_planning_questions_are_retained_without_creating_a_mandatory_handoff():
    from podgen.runtime.editorial.invocation.research import structured_requests

    request = dict(
        question="Optional wider context", why_needed="Interesting but not necessary", blocking=False
    )
    response = dict(
        output=[
            dict(
                type="message",
                content=[dict(type="output_text", text=json.dumps(dict(research_requests=[request])))],
            )
        ]
    )
    history = SimpleNamespace(of_kind=lambda _: [])
    assert structured_requests(response, 0, history) == []
    request["blocking"] = True
    response["output"][0]["content"][0]["text"] = json.dumps(dict(research_requests=[request]))
    assert structured_requests(response, 0, history) == [request]


def test_structured_research_request_pauses_before_final_review_and_resumes_same_response(monkeypatch):
    from podgen.sources.material_requests import MaterialResolution

    journal, profile, limits, corpus = research_setup(monkeypatch)
    corpus._materials = SimpleNamespace(runtime_admissions=[])
    corpus.refresh = lambda: None
    sent, operations = [], []

    class Resolver:
        pending = True

        def restore(self, **kwargs):
            return ()

        def resolve(self, name, args, **kwargs):
            assert name == "request_research" and args["question"] == "Exact missing question?"
            operations.append(kwargs["operation_id"])
            return MaterialResolution(
                dict(status="pending", handoff_ref={"saved": True})
                if self.pending
                else dict(status="resolved", report_id="X1")
            )

    resolver = Resolver()
    corpus.material_resolver = resolver

    def handler(request):
        body = json.loads(request.content)
        sent.append(body)
        if len(sent) == 1:
            output = [
                dict(
                    type="message",
                    role="assistant",
                    status="completed",
                    content=[
                        dict(
                            type="output_text",
                            text=json.dumps(
                                dict(
                                    answer="unfinished",
                                    research_requests=[
                                        dict(
                                            question="Exact missing question?",
                                            why_needed="Verify the necessary account.",
                                        )
                                    ],
                                )
                            ),
                        )
                    ],
                )
            ]
        else:
            assert "material_request_resolutions" in json.dumps(body["input"])
            output = [final()]
        return answer(body, len(sent), output)

    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
        gateway = ModelGateway(
            journal, lambda _: OpenAIProvider("local", http_client=client), source_corpus=corpus
        )
        with pytest.raises(RunFailure, match="source_material_handoff_pending"):
            invoke(gateway, journal.root, profile, limits)
        assert len(sent) == 1
        resolver.pending = False
        assert invoke(gateway, journal.root, profile, limits) == '{"answer":"done"}'
    assert len(sent) == 2 and len(operations) == 2 and len(set(operations)) == 1
