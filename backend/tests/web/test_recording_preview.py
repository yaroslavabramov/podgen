"""Short auditions reuse the actual recording operator, prompts, receipts and speech owner."""

import pytest

from podgen.audio.synthesis.contracts import MODELS
from podgen.domain.contracts.common import ArtifactRef
from podgen.runtime.editorial.journal import WritingJournal
from podgen.web.auditions.preview_preparation import prepare
from podgen.web.casting.compilation import default_cast
from podgen.web.casting_routes import AuditionInput
from podgen.web.config import Preset
from podgen.writing.hosts import ShowHosts
from tests.episode_production_support import Speech, setup_episode
from tests.support.casting import ConversationProvider, Voices
from tests.support.dialogue_recording import HOSTS
from tests.support.independent_readings import ReadingProvider
from tests.support.web_worker import claim_preview, run_preview


@pytest.mark.parametrize("language", ["ru", "en"])
@pytest.mark.parametrize("dialogue", [True, False])
def test_preview_uses_only_recording_and_one_speech_request(
    web, repo, scope, producer, monkeypatch, language, dialogue
):
    store, row, config, body = admitted(web, repo, scope, producer, monkeypatch, language, dialogue)
    client = web[0]
    assert row["prepared"]["version"] == "host-recording-preview/2"
    assert prepare(store, config, body, Voices())["audition_id"] == row["audition_id"]
    store.enqueue(row["audition_id"], row["prepared"]["manifest_hash"], True)
    job = claim_preview(store)
    models = ConversationProvider() if dialogue else ReadingProvider()
    speech = Speech()
    run_preview(store, job, model_provider=lambda _: models, audio_transport=speech)
    done = store.get(row["audition_id"])
    assert done["status"] == "completed" and done["result"]["preview_version"] == "host-recording-preview/2"
    assert models.requests and {r["metadata"]["podgen_stage"] for r in models.requests} == {"draft"}
    if dialogue:
        assert [r["metadata"]["podgen_recording_role"] for r in models.requests] == [
            "record-teller",
            "record-listener",
            "record-teller",
        ]
        assert all(r["tools"] == [] and r["tool_choice"] == "none" for r in models.requests)
    assert all(t.get("type") != "web_search" for r in models.requests for t in r.get("tools", []))
    assert len(speech.calls) == 1
    from uuid import UUID

    journal = WritingJournal(repo, scope[0])
    run_id = UUID(row["prepared"]["command"]["run_id"])
    manifest = journal.manifest(run_id)
    for request in models.requests:
        role = request["metadata"].get("podgen_recording_role", "draft")
        pinned = manifest["conversation_recording"]["prompt_refs"] if dialogue else manifest["prompt_refs"]
        ref = ArtifactRef.model_validate(pinned[role])
        assert request["instructions"] == repo.get(scope[0], ref).payload["template"]
        if dialogue:
            from podgen.writing.prompts.composition import read

            assert request["instructions"] == read(role + ".md")
        original = repo.get(scope[0], config.presets["preview"].config.settings.writer_profile_ref).payload
        assert request["model"] == original["model_revision_or_alias"]
        assert request["max_output_tokens"] == original["output_limit"]
        assert request["reasoning"] == original["generation_parameters"]["reasoning"]
    sent = len(models.requests)
    run_preview(store, job, model_provider=lambda _: models, audio_transport=speech)
    assert len(models.requests) == sent and len(speech.calls) == 1
    assert client.get(f"/api/auditions/{row['audition_id']}/audio").status_code == 200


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


def test_lost_speech_receipt_never_repeats_text_or_synthesis(web, repo, scope, producer, monkeypatch):
    from podgen.web.auditions.store import confirmation

    store, row, _, _ = admitted(web, repo, scope, producer, monkeypatch)
    store.enqueue(row["audition_id"], row["prepared"]["manifest_hash"], True)
    models = ConversationProvider()

    class Lost(Speech):
        def submit(self, request, credential):
            self.calls.append(request)
            raise RuntimeError("Connection lost after dispatch")

    speech = Lost()
    first = run_preview(store, claim_preview(store), model_provider=lambda _: models, audio_transport=speech)
    assert first["status"] == "interrupted"
    sent = len(models.requests)
    store.enqueue(row["audition_id"], confirmation(first), True)
    retried = run_preview(
        store, claim_preview(store), model_provider=lambda _: models, audio_transport=speech
    )
    assert retried["status"] == "failed" and retried["error_code"] == "audition_audio_outcome_unknown"
    assert len(models.requests) == sent and len(speech.calls) == 1
    assert web[0].get(f"/api/auditions/{row['audition_id']}/audio").status_code == 409


def test_concurrent_preview_admission_has_one_frozen_identity(web, repo, scope, producer, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    from podgen.domain.errors import Conflict

    store, row, config, body = admitted(web, repo, scope, producer, monkeypatch)
    # A changed character creates a new identity; simultaneous prepares must converge.
    body.cast.hosts[0].manner += " Uses dry humor."

    def request(_):
        try:
            return prepare(store, config, body, Voices())["audition_id"]
        except Conflict as error:
            assert error.code == "evaluation_run_busy"
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        values = list(pool.map(request, range(2)))
    final = prepare(store, config, body, Voices())
    assert final["audition_id"] != row["audition_id"]
    assert all(v is None or v == final["audition_id"] for v in values)
    assert len(store.list()) == 2
