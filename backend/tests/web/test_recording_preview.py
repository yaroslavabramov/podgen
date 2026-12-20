"""The cast preview reads a fixed text with the chosen voices in one speech request."""

import pytest

from podgen.audio.synthesis.contracts import MODELS
from podgen.web.auditions.preview import VERSION, lines, prepare
from podgen.web.auditions.store import confirmation
from podgen.web.casting.compilation import default_cast
from podgen.web.casting_routes import AuditionInput
from podgen.web.config import Preset
from podgen.writing.hosts import ShowHosts
from tests.episode_production_support import Speech, setup_episode
from tests.support.casting import Voices
from tests.support.dialogue_recording import HOSTS
from tests.support.web_worker import claim_preview, run_preview


@pytest.mark.parametrize("language", ["ru", "en"])
@pytest.mark.parametrize("dialogue", [True, False])
def test_preview_speaks_the_fixed_text_once(web, repo, scope, producer, monkeypatch, language, dialogue):
    store, row, config, body = admitted(web, repo, scope, producer, monkeypatch, language, dialogue)
    assert row["prepared"]["version"] == VERSION
    assert prepare(store, config, body, Voices())["audition_id"] == row["audition_id"]
    store.enqueue(row["audition_id"], row["prepared"]["manifest_hash"], True)
    job = claim_preview(store)
    speech = Speech()
    run_preview(store, job, audio_transport=speech)
    done = store.get(row["audition_id"])
    assert done["status"] == "completed", done["error_code"]
    spoken = done["result"]["utterances"]
    assert [u["text"] for u in spoken] == lines(language)
    assert len({u["speaker"] for u in spoken}) == (2 if dialogue else 1)
    assert done["result"]["cost"]["text_usd"] == "0"
    run_preview(store, job, audio_transport=speech)
    assert len(speech.calls) == 1
    assert web[0].get(f"/api/auditions/{row['audition_id']}/audio").status_code == 200


def admitted(web, repo, scope, producer, monkeypatch, language="ru", dialogue=True):
    client, _, config, _ = web
    production, *_ = setup_episode(
        repo, scope, producer, monkeypatch, hosts=ShowHosts.model_validate(HOSTS) if dialogue else None
    )
    raw = production.model_dump(mode="json")
    raw["output_language"] = language
    raw["settings"]["audio_profile"]["synthesis"].update(
        provider="gemini", model_id=MODELS["gemini"], output_language=language
    )
    preset = Preset("preview", "Pair", type(production).model_validate(raw))
    config.presets[preset.id] = preset
    store = client.app.state.auditions
    body = AuditionInput(
        preset_id=preset.id, preset_hash=preset.fingerprint, audience="Adults", cast=default_cast(preset)
    )
    row = prepare(store, config, body, Voices())
    return store, row, config, body


def test_lost_speech_receipt_never_repeats_synthesis(web, repo, scope, producer, monkeypatch):
    store, row, _, _ = admitted(web, repo, scope, producer, monkeypatch)
    store.enqueue(row["audition_id"], row["prepared"]["manifest_hash"], True)

    class Lost(Speech):
        def submit(self, request, credential):
            self.calls.append(request)
            raise RuntimeError("Connection lost after dispatch")

    speech = Lost()
    first = run_preview(store, claim_preview(store), audio_transport=speech)
    assert first["status"] == "interrupted"
    store.enqueue(row["audition_id"], confirmation(first), True)
    retried = run_preview(store, claim_preview(store), audio_transport=speech)
    assert retried["status"] == "failed" and retried["error_code"] == "audition_audio_outcome_unknown"
    assert len(speech.calls) == 1
    assert web[0].get(f"/api/auditions/{row['audition_id']}/audio").status_code == 409
