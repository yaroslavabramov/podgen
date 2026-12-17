import json
from uuid import UUID

import pytest

from podgen.episodes.production.prepare import prepare
from podgen.runtime.evaluation.contracts import RunFailure
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.evaluation.usage import attempt_usage
from podgen.runtime.models.contracts import ProviderFault
from podgen.runtime.models.messages_wire import messages_request
from podgen.writing.hosts import ShowHosts
from podgen.writing.recording import (
    LISTENER,
    TELLER,
    Conversation,
    RecordingSpec,
    budgets,
    parse_listener,
    parse_teller,
    teller_plan,
)
from podgen.writing.recording_opening import OPENING_ROLE
from tests.episode_production_support import setup_episode
from tests.support.dialogue_recording import HOSTS, Studio

PLAN = dict(
    status="ready",
    plan=dict(
        acts=[
            dict(
                act_id="A1",
                promises_opened=["x"],
                estimated_seconds_range=dict(min_seconds=20, max_seconds=40),
            ),
            dict(
                act_id="A2",
                promises_addressed=["x"],
                estimated_seconds_range=dict(min_seconds=40, max_seconds=60),
            ),
        ]
    ),
)


def test_clock_budgets_and_teller_view_hide_planner_bookkeeping():
    assert budgets(PLAN, "2.5") == dict(A1=75, A2=125)
    acts = teller_plan(PLAN)["plan"]["acts"]
    assert all("promises_opened" not in act and "promises_addressed" not in act for act in acts)
    assert "promises_opened" in PLAN["plan"]["acts"][0]


def test_turns_are_plain_speech_with_act_labels_and_markers():
    acts = dict(A1=75, A2=125)
    assert parse_teller("[A1]\nРаз.\n\nДва.\n\n[A2]\nТри.\n[END]", acts) == dict(
        paragraphs=[dict(act="A1", text="Раз."), dict(act=None, text="Два."), dict(act="A2", text="Три.")],
        episode_complete=True,
    )
    with pytest.raises(ValueError, match="recording_unknown_act"):
        parse_teller("[A9]\nНет.", acts)
    assert parse_listener("[SILENT]") == dict(speak=False, text="")
    assert parse_listener(" Как это? ") == dict(speak=True, text="Как это?")
    with pytest.raises(ValueError):
        parse_listener("Хм. [SILENT]")


def test_each_speaker_sees_its_own_words_as_its_turns_and_the_clock_last():
    conversation = Conversation(RecordingSpec(hosts=ShowHosts.model_validate(HOSTS)), PLAN)
    conversation.teller_output(parse_teller("[A1]\nРаз.\n\nДва.\n\n[A2]\nТри.", dict(A1=75, A2=125)))
    assert conversation.listener_output(dict(speak=False, text="")) is False  # "Два." plays without a request
    listener = conversation.messages(LISTENER, dict(output_language="ru"))
    assert [m["role"] for m in listener] == ["user", "assistant", "user"]
    assert listener[1]["content"][0]["text"] == "[SILENT]" and listener[2]["content"][-1]["text"] == "Два."
    assert "Studio clock" not in str(listener)
    assert conversation.listener_output(dict(speak=True, text="Как это?")) is True
    assert conversation.queue == []  # "Три." was prepared but never spoken
    teller = conversation.messages(TELLER, dict(story="plan"))
    assert [m["role"] for m in teller] == ["user", "assistant", "user", "assistant", "user"]
    assert teller[1]["content"][0]["text"] == "[A1]\nРаз."
    assert teller[2]["content"][0]["text"] == "[Your co-host stays silent and listens.]"
    assert teller[4]["content"][-2]["text"] == "Как это?"
    assert "prompt_cache_breakpoint" in teller[4]["content"][-2]
    assert teller[4]["content"][-1]["text"].startswith("[Studio clock]")
    wire = messages_request(
        dict(
            model="m",
            instructions="i",
            input=teller,
            reasoning=dict(effort="medium"),
            text={},
            max_output_tokens=10,
        )
    )
    assert "format" not in wire["output_config"]
    assert [m["role"] for m in wire["messages"]] == ["user", "assistant", "user", "assistant", "user"]
    assert wire["messages"][4]["content"][-2]["cache_control"]["type"] == "ephemeral"
    assert [row["text"] for row in conversation.spoken()] == ["Раз.", "Два.", "Как это?"]
    conversation.teller_output(parse_teller("Конец.\n[END]", dict(A1=75, A2=125)))
    assert conversation.finished and conversation.script()["utterances"][-1] == dict(
        speaker="ПАВЕЛ", text="Конец."
    )


def test_opening_hands_off_even_when_teller_prepares_both_parts_and_listener_stays_silent():
    conversation = Conversation(
        RecordingSpec(hosts=ShowHosts.model_validate(HOSTS)), PLAN, single_opening_turn=True
    )
    conversation.teller_output(parse_teller("Я Павел.\n\nА я Анна.\n[END]", conversation.acts))
    assert conversation.listener_due

    def listener_texts():
        messages = conversation.messages(LISTENER, {}, listener_opening="Opening cue")
        return [piece["text"] for message in messages for piece in message["content"]]

    assert listener_texts().count("Opening cue") == 1
    assert conversation.listener_output(parse_listener("[SILENT]"))
    assert not conversation.finished
    assert [row["text"] for row in conversation.spoken()] == ["Я Павел."]
    conversation.teller_output(parse_teller("Продолжим.\n\nКонец.\n[END]", conversation.acts))
    assert "Opening cue" not in listener_texts()
    assert not conversation.listener_output(parse_listener("[SILENT]"))
    assert conversation.finished


def test_opening_rejects_invalid_speaker_before_any_words_are_released():
    from podgen.runtime.evaluation.recording_stage import accept_speech
    from podgen.runtime.evaluation.validation import RoleOutputError

    conversation = Conversation(
        RecordingSpec(hosts=ShowHosts.model_validate(HOSTS)), PLAN, shared_opening=True
    )
    lines = [dict(speaker="ПАВЕЛ", text="Один."), dict(speaker="unknown", text="Два.")]
    with pytest.raises(RoleOutputError):
        accept_speech(conversation, OPENING_ROLE, json.dumps(dict(utterances=lines)))
    assert not conversation.rows
    lines[1]["speaker"] = "АННА"
    assert accept_speech(conversation, OPENING_ROLE, json.dumps(dict(utterances=lines))) == TELLER
    assert conversation.script()["utterances"] == lines
    assert conversation.clock()["spoken_in_episode"] == 2


def test_dialogue_episode_records_the_draft_and_voices_each_host(repo, scope, producer, monkeypatch):
    studio = Studio()
    config, runner, hosted, models, speech, fetcher = setup_episode(
        repo, scope, producer, monkeypatch, hosts=ShowHosts.model_validate(HOSTS), models=studio
    )
    prepare(repo, scope[0], config)
    result = runner.run()
    assert result["status"] == "assembled", result.get("error_code")
    recorded = [b for b in studio.requests if b["metadata"].get("podgen_recording_role")]
    roles = [b["metadata"]["podgen_recording_role"] for b in recorded]
    assert roles == [OPENING_ROLE, TELLER, LISTENER, TELLER]
    assert all(b["metadata"]["podgen_stage"] == "draft" for b in recorded)
    brief = json.loads(recorded[0]["input"][0]["content"][0]["text"])
    assert set(brief) == {"output_language", "hosts", "storyteller_card"}
    assert brief["storyteller_card"]["speaker"] == HOSTS["hosts"][0]["speaker_id"]
    assert recorded[1]["input"][1]["content"][0]["text"] == "Привет, Анна."
    assert recorded[1]["input"][-1]["content"][-2]["text"].startswith("[Both hosts are on air.")
    assert recorded[3]["input"][-1]["content"][-2]["text"] == "А почему так?"
    from podgen.writing.prompts.composition import read

    assert [b["instructions"] for b in recorded] == [read(role + ".md") for role in roles]
    synthesized = json.dumps([call.model_dump(mode="json") for call in speech.calls], ensure_ascii=False)
    assert "anna-voice" in synthesized and "pavel-voice" in synthesized
    before = len(studio.requests)
    assert runner.run() == result and len(studio.requests) == before


def test_interrupted_recording_resumes_without_repeating_paid_turns(repo, scope, producer, monkeypatch):
    studio = Studio()
    config, runner, *_ = setup_episode(
        repo, scope, producer, monkeypatch, hosts=ShowHosts.model_validate(HOSTS), models=studio
    )
    prepare(repo, scope[0], config)
    original = Conversation.listener_output
    crashed = []

    def crash_once(conversation, output):
        if not crashed:
            crashed.append(True)
            raise RuntimeError("process stopped after the listener's paid response was saved")
        return original(conversation, output)

    monkeypatch.setattr(Conversation, "listener_output", crash_once)
    with pytest.raises(RuntimeError):
        runner.run()

    def recorded():
        return [
            b["metadata"]["podgen_recording_role"]
            for b in studio.requests
            if b["metadata"].get("podgen_recording_role")
        ]

    assert recorded() == [OPENING_ROLE, TELLER, LISTENER]
    result = runner.run()
    assert result["status"] == "assembled", result.get("error_code")
    assert recorded() == [
        OPENING_ROLE,
        TELLER,
        LISTENER,
        TELLER,
    ]  # the saved teller and listener turns were not resubmitted


def test_recording_recovers_two_failed_counts_without_repeating_paid_turns(
    repo, scope, producer, monkeypatch
):
    class FailingCounts(Studio):
        def __init__(self):
            super().__init__()
            self.failed_after = set()

        def recorded(self):
            return [
                body["metadata"] for body in self.requests if body["metadata"].get("podgen_recording_role")
            ]

        def count(self, body):
            paid = len(self.recorded())
            if 1 <= paid <= 2 and paid not in self.failed_after:
                self.failed_after.add(paid)
                raise ProviderFault("provider_transport_error")
            return super().count(body)

    studio = FailingCounts()
    config, runner, *_ = setup_episode(
        repo, scope, producer, monkeypatch, hosts=ShowHosts.model_validate(HOSTS), models=studio
    )
    prepare(repo, scope[0], config)
    for expected in (["0"], ["0", "1"]):
        with pytest.raises(RunFailure, match="provider_transport_error"):
            runner.run()
        assert [turn["podgen_source_turn"] for turn in studio.recorded()] == expected

    result = runner.run()
    assert result["status"] == "assembled", result.get("error_code")
    assert [(row["podgen_source_turn"], row["podgen_recording_role"]) for row in studio.recorded()] == [
        ("0", OPENING_ROLE),
        ("1", TELLER),
        ("2", LISTENER),
        ("3", TELLER),
    ]
    journal = EvaluationJournal(repo, scope[0])
    attempts = journal.attempts(UUID(runner.progress["writing_run_id"]), "draft")
    assert [row["attempt_kind"] for row in attempts] == ["role", "technical_retry", "technical_retry"]
    assert [attempt_usage(journal, row, 24576) for row in attempts] == [
        dict(input=100, output=20),
        dict(input=100, output=20),
        dict(input=200, output=40),
    ]
    assert runner.run() == result and len(studio.recorded()) == 4


def test_final_response_and_output_retry_as_one_checkpoint(repo, scope, producer, monkeypatch):
    from podgen.persistence.database import query
    from podgen.persistence.private_journal import semantic

    studio = Studio()
    config, runner, *_ = setup_episode(
        repo, scope, producer, monkeypatch, hosts=ShowHosts.model_validate(HOSTS), models=studio
    )
    prepare(repo, scope[0], config)
    publish = semantic.publish
    attempt = []

    def stop_before_result(repository, tx, project, command):
        if command.semantic_result.payload.get("stage") == "draft":
            attempt.append(command.attempt_id)
            assert command.kind == "attempt_output"
            assert [v["payload"]["event_kind"] for v in command.views] == ["source_tools_final_response"]
            raise RuntimeError("SYNTHETIC interrupted role publication")
        return publish(repository, tx, project, command)

    def checkpoints():
        with repo.database.read_transaction() as tx:
            return (
                query(
                    tx,
                    """SELECT checkpoint_kind FROM execution_entries
                WHERE project_id=:p AND attempt_id=:a ORDER BY revision""",
                    p=scope[0],
                    a=attempt[0],
                )
                .scalars()
                .all()
            )

    def recordings():
        return [body for body in studio.requests if body["metadata"].get("podgen_recording_role")]

    with monkeypatch.context() as interrupt:
        interrupt.setattr(semantic, "publish", stop_before_result)
        with pytest.raises(RuntimeError, match="interrupted role publication"):
            runner.run()
    receipts = checkpoints()
    assert receipts[-1] == "provider_receipt" and "attempt_response" not in receipts
    sent = recordings()
    assert sent and len(sent) == receipts.count("provider_receipt")
    assert runner.run()["status"] == "assembled"
    assert recordings() == sent
    assert checkpoints() == [*receipts, "attempt_output"]
    journal = EvaluationJournal(repo, scope[0])
    draft = journal.invocation(UUID(runner.progress["writing_run_id"]), "draft")
    assert draft["status"] == "completed"
    assert json.loads(journal.last_response(draft))["usage"] == dict(
        input_tokens=draft["input_tokens"], output_tokens=draft["output_tokens"]
    )
