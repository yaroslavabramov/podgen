"""Show casting through real persistence/native journals, without external inference."""

from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import ValidationError

from podgen.domain.errors import Conflict, ContractError
from podgen.episodes.production.journal import ProductionJournal
from podgen.web.auditions.voice import prepare as prepare_voice
from podgen.web.casting.compilation import compile_production, default_cast, normalize
from podgen.web.casting.contracts import CastInput
from podgen.web.casting.voices import VoiceLibrary
from podgen.web.config import Preset
from podgen.writing.hosts import ShowHosts
from tests.episode_production_support import Speech, setup_episode
from tests.support.casting import Voices
from tests.support.dialogue_recording import HOSTS
from tests.support.web_worker import claim_preview, run_preview


def cast(preset):
    value = default_cast(preset)
    value.hosts[0].name = "Новый ведущий"
    value.hosts[0].manner = "Внимательно объясняет, спокойно шутит."
    return value


def test_cast_is_pinned_and_names_do_not_replace_speaker_ids(web, show_body):
    client, store, config, _ = web
    c = cast(config.presets["local"])
    show = client.post("/api/shows", json=dict(show_body, cast=c.model_dump(mode="json")))
    assert show.status_code == 201, show.text
    show = show.json()
    body = dict(
        run_id=str(uuid4()),
        show_id=show["id"],
        show_revision=1,
        topic="Вопрос?",
        minutes=30,
        knowledge_cutoff="2026-12-02",
    )
    result = client.post("/api/episodes", json=body)
    assert result.status_code == 201, result.text
    row = ProductionJournal(store.repo, store.project, UUID(body["run_id"])).read()
    assert row["configuration"]["speaker_label"] == c.hosts[0].name
    assert row["configuration"]["narrator_character"] == c.hosts[0].manner
    c.hosts[0].name = "Следующее имя"
    assert (
        client.put(
            "/api/shows/" + show["id"],
            json=dict(show_body, cast=c.model_dump(mode="json"), expected_revision=1),
        ).status_code
        == 200
    )
    assert client.post("/api/episodes", json=body).status_code == 201
    assert (
        ProductionJournal(store.repo, store.project, UUID(body["run_id"])).read()["configuration"]
        == row["configuration"]
    )


def test_legacy_configuration_and_cast_contract(web, show_body):
    preset = web[2].presets["local"]
    legacy = compile_production(
        preset, show_body, run_id=uuid4(), topic="Question", minutes=30, cutoff="2026-12-02"
    )
    assert "narrator_character" not in legacy.model_dump(mode="json")
    assert "speech_rate_basis" not in ShowHosts.model_validate(HOSTS).model_dump(mode="json")
    c = default_cast(preset)
    c.hosts[0].manner_preset = "warm"
    assert normalize(preset, c).hosts[0].manner_preset is None
    invalid = c.model_dump(mode="json")
    invalid["hosts"][0]["role"] = "listener"
    with pytest.raises(ValidationError):
        CastInput.model_validate(invalid)


def test_catalog_batches_language_and_new_voices(web, monkeypatch):
    preset = web[2].presets["local"]
    raw = preset.config.model_dump(mode="json")
    raw["settings"]["audio_profile"]["synthesis"].update(provider="gemini", model_id="gemini-3.8-flash-tts")
    preset = Preset("gemini", "Gemini", type(preset.config).model_validate(raw))
    calls = []

    def response(request):
        calls.append(request)
        assert request.url.params["language_code"] == "ru-RU"
        return httpx.Response(
            200, json=dict(voices=[dict(id="fresh", display_name="Fresh", type="prebuilt")])
        )

    with httpx.Client(transport=httpx.MockTransport(response)) as client:
        library = VoiceLibrary(client)
        c = default_cast(preset)
        c.hosts[0].voice_id = "fresh"
        library.validate(preset, c)
        assert len(calls) == 1
        assert library.get(preset, "Kore")["id"] == "Kore" and len(calls) == 1
        assert len(library.list(preset)["items"]) == 31
        c.hosts[0].voice_id = "missing"
        with pytest.raises(ContractError, match="voice_not_available"):
            library.validate(preset, c)


def test_voice_sample_consent_concurrency_native_reuse_and_audio(web, monkeypatch):
    client, store, config, _ = web
    auditions = client.app.state.auditions
    p = config.presets["local"]
    row = prepare_voice(auditions, config, p.id, p.fingerprint, "fresh", Voices())
    assert row["status"] == "prepared"
    assert (
        prepare_voice(auditions, config, p.id, p.fingerprint, "fresh", Voices())["audition_id"]
        == row["audition_id"]
    )
    with pytest.raises(Conflict, match="audition_confirmation_changed"):
        auditions.enqueue(row["audition_id"], "0" * 64, True)
    with pytest.raises(Conflict, match="paid_previews_disabled"):
        auditions.enqueue(row["audition_id"], row["prepared"]["manifest_hash"], False)

    def enqueue(_):
        return auditions.enqueue(row["audition_id"], row["prepared"]["manifest_hash"], True)["status"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(enqueue, range(2))) == ["queued", "queued"]
    job = claim_preview(auditions)
    assert claim_preview(auditions) is None
    speech = Speech()
    run_preview(auditions, job, audio_transport=speech)
    done = auditions.get(row["audition_id"])
    assert done["status"] == "completed" and len(speech.calls) == 1
    run_preview(auditions, job, audio_transport=speech)
    assert len(speech.calls) == 1
    response = client.get(f"/api/auditions/{row['audition_id']}/audio", headers={"Range": "bytes=0-99"})
    assert response.status_code == 206 and len(response.content) == 100
    assert client.get(f"/api/auditions/{uuid4()}").status_code == 404
    # Voice-only samples never crowd out conversation comparisons.
    assert client.get("/api/auditions").json()["items"] == []


def test_dialogue_compiler_retains_roles_voices_and_revision_identity(
    web, repo, scope, producer, monkeypatch, show_body
):
    production, *_ = setup_episode(repo, scope, producer, monkeypatch, hosts=ShowHosts.model_validate(HOSTS))
    preset = Preset("duo", "Duo", production)
    c = cast(preset)
    c.hosts[0].role, c.hosts[1].role = "listener", "teller"
    c.hosts[0].voice_id, c.hosts[1].voice_id = "voice-one", "voice-two"
    values = []
    for _ in range(2):
        result = compile_production(
            preset,
            dict(show_body, cast=c.model_dump(mode="json")),
            run_id=uuid4(),
            topic="Question",
            minutes=30,
            cutoff="2026-12-02",
        )
        values.append(result.hosts)
    assert values[0] == values[1]
    assert values[0].host("listener").speaker_id == "host-1"
    assert values[0].host("listener").knowledge_boundary
    assert values[0].speech_rate_basis == "inherited_estimate"
    assert values[0].host("teller").voice_id == "voice-two"
    with pytest.raises(ValidationError):
        CastInput.model_validate(
            dict(c.model_dump(mode="json"), hosts=[c.hosts[0].model_dump(mode="json")] * 2)
        )


def test_voice_unknown_outcome_never_resubmits(web):
    client, _, config, _ = web
    auditions = client.app.state.auditions
    p = config.presets["local"]
    row = prepare_voice(auditions, config, p.id, p.fingerprint, "fresh", Voices())
    auditions.enqueue(row["audition_id"], row["prepared"]["manifest_hash"], True)
    job = claim_preview(auditions)

    class Unknown:
        calls = 0

        def submit(self, *args):
            self.calls += 1
            raise RuntimeError("connection disappeared after dispatch")

    transport = Unknown()
    from podgen.web.auditions.store import confirmation

    first = run_preview(auditions, job, audio_transport=transport)
    assert first["status"] == "interrupted"
    assert claim_preview(auditions) is None
    with pytest.raises(Conflict, match="audition_confirmation_changed"):
        auditions.enqueue(row["audition_id"], row["prepared"]["manifest_hash"], True)
    auditions.enqueue(row["audition_id"], confirmation(first), True)
    retried = run_preview(auditions, claim_preview(auditions), audio_transport=transport)
    assert retried["status"] == "failed" and retried["error_code"] == "voice_sample_outcome_unknown"
    assert transport.calls == 1
    assert client.get(f"/api/auditions/{row['audition_id']}/audio").status_code == 409


def test_revocation_prevents_catalog_publication_and_queued_dispatch(web, monkeypatch):
    from podgen.persistence.database import query

    client, store, config, _ = web
    auditions = client.app.state.auditions
    p = config.presets["local"]
    row = prepare_voice(auditions, config, p.id, p.fingerprint, "fresh", Voices())
    auditions.enqueue(row["audition_id"], row["prepared"]["manifest_hash"], True)
    job = claim_preview(auditions)
    with store.repo.database.transaction() as tx:
        query(
            tx,
            "DELETE FROM project_members WHERE project_id=:p AND actor_id=:a",
            p=store.project,
            a=store.repo.actor_id,
        )
    speech = Speech()
    stopped = run_preview(auditions, job, audio_transport=speech)
    assert stopped["status"] == "interrupted" and stopped["error_code"] == "job_grant_revoked"
    assert speech.calls == []
    assert client.get(f"/api/auditions/{row['audition_id']}").status_code == 404
    assert client.get(f"/api/auditions/{row['audition_id']}/audio").status_code == 404
    assert client.get("/api/auditions").status_code == 404


def test_conversation_history_keyset_pagination(web):
    _, store, _, _ = web
    auditions = web[0].app.state.auditions
    ids = []
    for i in range(23):
        identity = uuid4()
        ids.append(identity)
        auditions.insert(
            identity,
            str(i),
            str(i),
            {"cast": {}, "preset_id": "local"},
            {"manifest_hash": "a" * 64, "max_cost_usd": "1"},
        )
    first = web[0].get("/api/auditions").json()
    second = web[0].get("/api/auditions", params={"before": first["next_cursor"]}).json()
    assert len(first["items"]) == 20 and len(second["items"]) == 3 and second["next_cursor"] is None
    assert set(a["id"] for a in first["items"]).isdisjoint(a["id"] for a in second["items"])


def test_voice_pagination_reauthorizes_before_each_provider_request(web):
    from podgen.domain.errors import AccessDenied
    from podgen.persistence.database import query

    _, store, config, _ = web
    original = config.presets["local"]
    raw = original.config.model_dump(mode="json")
    raw["settings"]["audio_profile"]["synthesis"].update(provider="gemini", model_id="gemini-3.8-flash-tts")
    preset = Preset("gemini", "Gemini", type(original.config).model_validate(raw))
    calls = []

    def authorize():
        with store.repo.database.read_transaction() as tx:
            store.authorize(tx)

    def response(request):
        calls.append(request)
        with store.repo.database.transaction() as tx:
            query(
                tx,
                "DELETE FROM project_members WHERE project_id=:p AND actor_id=:a",
                p=store.project,
                a=store.repo.actor_id,
            )
        return httpx.Response(200, json={"voices": [], "next_page_token": "second-page"})

    with httpx.Client(transport=httpx.MockTransport(response)) as client:
        library = VoiceLibrary(client, authorize=authorize)
        with pytest.raises(AccessDenied):
            library.get(preset, "unknown")
    assert len(calls) == 1


def test_new_cast_defaults_are_independent_of_host_names_and_assigned_roles(
    web, repo, scope, producer, monkeypatch, show_body
):
    from podgen.episodes.production.topic import speakers
    from podgen.writing.recording import RecordingSpec, data

    client, _, config, _ = web
    production, *_ = setup_episode(repo, scope, producer, monkeypatch, hosts=ShowHosts.model_validate(HOSTS))
    preset = config.presets["duo"] = Preset("duo", "Duo", production)
    presets = client.get("/api/session").json()["presets"]
    pair = next(item["default_cast"] for item in presets if item["id"] == preset.id)
    first, second = pair["hosts"]
    assert (first["manner_preset"], second["manner_preset"]) == ("dry", "journalist")
    assert pair["relationship_preset"] == "longtime_colleagues"
    first["name"], second["name"] = "Lee", "Kim"
    show = client.post(
        "/api/shows", json=dict(show_body, preset_id=preset.id, preset_hash=preset.fingerprint, cast=pair)
    )
    assert show.status_code == 201, show.text
    assert show.json()["cast"] == pair
    result = compile_production(
        preset,
        show.json(),
        run_id=uuid4(),
        topic="Question",
        minutes=30,
        cutoff="2026-12-02",
        storyteller_id=second["id"],
    )
    view = data({}, RecordingSpec(hosts=result.hosts))
    assert view["situation"] == pair["relationship"]
    assert [h["role"] for h in view["hosts"]] == ["listener", "teller"]
    assert [h["character"] for h in view["hosts"]] == [first["manner"], second["manner"]]
    assert [s["function"] for s in speakers(result)] == [first["manner"], second["manner"]]
    prose = " ".join([view["situation"], first["manner"], second["manner"]])
    assert all(name not in prose for name in ("Pavel", "Anna", "Павел", "Анна"))
