import json
from uuid import uuid4

import pytest

from podgen.audio.synthesis import speech
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import ContractError
from podgen.episodes.production.audio import partition
from podgen.episodes.production.prepare import prepare
from podgen.web.content import master
from podgen.writing.hosts import ShowHosts
from tests.episode_production_support import setup_episode
from tests.support.dialogue_recording import HOSTS, Studio


def test_speech_offsets_use_spoken_words_and_legacy_fragments_remain_exact():
    text = "Да. *(смеётся)* Уже? (Уже.) *(laughs)*"
    spoken = "Да. Уже? (Уже.)"
    assert speech.spoken_text(text, speech.DIALOGUE) == spoken
    assert speech.spoken_text("*(Смеется)* Привет.", speech.DIALOGUE) == "Привет."
    assert speech.spoken_text("«*(смеётся)*»", speech.DIALOGUE) == "«*(смеётся)*»"
    assert speech.spoken_text(text, None) == text
    ref = RuntimeRef(record_kind="tool_execution", record_id=uuid4())
    script = dict(utterances=[dict(speaker="A", text=text)])
    parts = partition(script, ref, 8, speech_projection=speech.DIALOGUE)
    assert len(parts) > 1
    assert "".join(spoken[s.start_char : s.end_char] for p in parts for s in p.selections) == spoken
    historical = partition(script, ref, 100)[0]
    assert historical.selections[0].end_char == len(text)
    assert speech.KEY not in historical.model_dump(mode="json")
    assert speech.spoken_text("Она смеётся (и я тоже).", speech.DIALOGUE) == "Она смеётся (и я тоже)."
    assert speech.spoken_text("Да. *(глубоко вздыхает)* *(waits)* Ещё.", speech.DIALOGUE) == "Да. Ещё."
    cue = dict(speaker="B", text="*(шум за окном)*")
    with pytest.raises(ContractError, match="episode_audio_no_spoken_words"):
        partition(dict(utterances=[cue]), ref, 80, speech_projection=speech.DIALOGUE)
    mixed = dict(utterances=[cue, *script["utterances"], cue])
    assert list(speech.spoken_rows(mixed, speech.DIALOGUE)) == [(1, dict(speaker="A", text=spoken))]
    assert partition(mixed, ref, 80, speech_projection=speech.DIALOGUE)[0].selections[0].utterance_index == 1


class WithCue(Studio):
    def submit(self, body, *, client_request_id):
        from podgen.runtime.models.contracts import WireReply

        response = super().submit(body, client_request_id=client_request_id)
        role = body["metadata"].get("podgen_recording_role")
        if role not in ("record-listener", "record-opening"):
            return response
        data = json.loads(response.body)
        content = data["output"][0]["content"][0]
        if role == "record-opening":
            opening = json.loads(content["text"])
            opening["utterances"][0]["text"] = "*(смеётся)* А почему так?"
            content["text"] = json.dumps(opening)
        else:
            content["text"] = "*(после паузы)*"
        return WireReply(json.dumps(data).encode())


def test_dialogue_keeps_editorial_text_and_assembles_spoken_words(repo, scope, producer, monkeypatch):
    config, runner, _, _, transport, _ = setup_episode(
        repo, scope, producer, monkeypatch, hosts=ShowHosts.model_validate(HOSTS), models=WithCue()
    )
    admitted = prepare(repo, scope[0], config)
    assert admitted["progress"][speech.KEY] == speech.DIALOGUE
    row = runner.run()
    assert row["status"] == "assembled", row["progress"].get("error_code")
    audio, _, result = master(repo, scope[0], row)
    source = result["source"]
    assert source[speech.KEY] == speech.DIALOGUE
    outcome = audio.base.read(RuntimeRef.model_validate(source["outcome_ref"]))
    approved = [u["text"] for u in outcome["output"]["utterances"]]
    silent = approved.index("*(после паузы)*")
    assert 0 < silent < len(approved) - 1
    assert [s["utterance_index"] for s in source["selectors"]] == [
        index for index in range(len(approved)) if index != silent
    ]
    assert approved[0].startswith("*(смеётся)* А почему так?")
    assert source["source"]["utterances"][0]["text"] == approved[0].removeprefix("*(смеётся)* ")
    wire = json.dumps([r.body for r in transport.calls], ensure_ascii=False)
    assert "А почему так?" in wire and "смеётся" not in wire and "паузы" not in wire
    count = len(transport.calls)
    assert runner.run() == row and len(transport.calls) == count
