import json
from uuid import uuid4

import pytest

from podgen.episodes.production.prepare import prepare
from podgen.runtime.models.contracts import WireReply
from podgen.writing.hosts import ShowHosts
from podgen.writing.recording import LISTENER, TELLER, Conversation, RecordingSpec, budgets, teller_plan
from tests.episode_production_support import setup_episode
from tests.research_material_provider import ResearchProvider, request_payload

HOSTS = dict(
    revision_id=str(uuid4()),
    words_per_second="2.5",
    situation="Pavel prepared today's story and tells it to Anna, who hears it for the first time.",
    hosts=[
        dict(
            speaker_id="ПАВЕЛ", display_name="Павел", role="teller", character="calm", voice_id="pavel-voice"
        ),
        dict(
            speaker_id="АННА",
            display_name="Анна",
            role="listener",
            character="quick and direct",
            knowledge_boundary="what an educated person knows",
            voice_id="anna-voice",
        ),
    ],
)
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


def test_conversation_releases_prepared_paragraphs_and_discards_them_after_an_interjection():
    conversation = Conversation(RecordingSpec(hosts=ShowHosts.model_validate(HOSTS)), PLAN)
    conversation.teller_output(
        dict(
            paragraphs=[
                dict(act="A1", text="Раз."),
                dict(act=None, text="Два."),
                dict(act="A2", text="Три."),
            ],
            episode_complete=False,
        )
    )
    assert conversation.listener_due and conversation.turns() == [dict(speaker="ПАВЕЛ", text="Раз.")]
    assert conversation.listener_output(dict(speak=False, text="")) is False  # the next paragraph plays
    assert conversation.listener_output(dict(speak=True, text="Как это?")) is False
    assert conversation.queue == [] and not conversation.listener_due  # "Три." was never spoken
    assert [row["text"] for row in conversation.spoken] == ["Раз.", "Два.", "Как это?"]
    assert conversation.clock()["spoken_in_current_act"] == 4 and conversation.clock()["acts_ahead"] == ["A2"]
    conversation.teller_output(dict(paragraphs=[dict(act="A2", text="Конец.")], episode_complete=True))
    assert conversation.finished
    assert conversation.script()["utterances"][-1] == dict(speaker="ПАВЕЛ", text="Конец.")
    with pytest.raises(ValueError, match="recording_unknown_act"):
        conversation.teller_output(dict(paragraphs=[dict(act="A9", text="Нет.")], episode_complete=False))


class Studio(ResearchProvider):
    """Plans, readings and revisions as usual; the draft is a recorded conversation."""

    def submit(self, body, *, client_request_id):
        role = body["metadata"].get("podgen_recording_role")
        if role is None:
            return super().submit(body, client_request_id=client_request_id)
        self.requests.append(body)
        data = request_payload(dict(body, input=[next(i for i in body["input"] if i.get("role") == "user")]))
        said = [turn for turn in data["conversation"] if turn["speaker"] == "АННА"]
        if role == TELLER:
            first = not data["conversation"]
            act = data["clock"]["current_act"]
            value = dict(
                paragraphs=[dict(act=act if first else None, text="Павел рассказывает дальше.")]
                + ([dict(act=None, text="Второй абзац, который Анна перебьёт.")] if first else []),
                episode_complete=not first,
            )
        else:
            assert "clock" not in data and "story" not in data  # the listener hears only the conversation
            value = dict(speak=not said, text="" if said else "А почему так?")
        text = json.dumps(value, ensure_ascii=False)
        return WireReply(
            json.dumps(
                dict(
                    id="resp_rec_" + str(len(self.requests)),
                    status="completed",
                    model=body["model"],
                    metadata=body["metadata"],
                    output=[
                        dict(type="message", role="assistant", content=[dict(type="output_text", text=text)])
                    ],
                    usage=dict(input_tokens=100, output_tokens=20),
                ),
                ensure_ascii=False,
            ).encode()
        )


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
    assert roles == [TELLER, LISTENER, TELLER]  # Anna interrupts; the prepared second paragraph is dropped
    assert all(b["metadata"]["podgen_stage"] == "draft" for b in recorded)
    teller = request_payload(dict(recorded[0], input=[recorded[0]["input"][0]]))
    assert "promises_opened" not in json.dumps(teller["story"])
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

    assert recorded() == [TELLER, LISTENER]
    result = runner.run()
    assert result["status"] == "assembled", result.get("error_code")
    assert recorded() == [
        TELLER,
        LISTENER,
        TELLER,
    ]  # the saved teller and listener turns were not resubmitted
