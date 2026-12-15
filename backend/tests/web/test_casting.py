"""Show casting through real persistence/native journals, without external inference."""

import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import ValidationError

from podgen.domain.errors import Conflict, ContractError
from podgen.episodes.production.journal import ProductionJournal
from podgen.runtime.models.contracts import WireReply
from podgen.web.auditions.execution import execute
from podgen.web.auditions.preparation import prepare
from podgen.web.auditions.voice import prepare as prepare_voice
from podgen.web.casting.compilation import compile_production, default_cast, normalize
from podgen.web.casting.contracts import CastInput
from podgen.web.casting.routes import AuditionInput
from podgen.web.casting.voices import VoiceLibrary
from podgen.web.config import Preset
from podgen.writing.hosts import ShowHosts
from tests.author_responses import author_response
from tests.episode_production_support import Speech, setup_episode
from tests.own_plan_provider import proposal
from tests.planning_choice_cases import answer_requested_selection
from tests.reading_audit_cases import report
from tests.test_dialogue_recording import HOSTS, Studio
from tests.test_editorial_independence import payload
from tests.test_independent_readings import ReadingProvider


class Voices:
    def validate(self, preset, cast):
        pass

    def get(self, preset, identity):
        return dict(id=identity, display_name=identity)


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
    with pytest.raises(Conflict, match="audition_quote_changed"):
        auditions.enqueue(row["audition_id"], "0" * 64, True)
    with pytest.raises(Conflict, match="paid_previews_disabled"):
        auditions.enqueue(row["audition_id"], row["prepared"]["manifest_hash"], False)

    def enqueue(_):
        return auditions.enqueue(row["audition_id"], row["prepared"]["manifest_hash"], True)["status"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(enqueue, range(2))) == ["queued", "queued"]
    job = auditions.claim()
    assert auditions.claim() is None
    speech = Speech()
    execute(auditions, job, paid=True, audio_transport=speech)
    done = auditions.get(row["audition_id"])
    assert done["status"] == "completed" and len(speech.calls) == 1
    execute(auditions, job, paid=True, audio_transport=speech)
    assert len(speech.calls) == 1
    response = client.get(f"/api/auditions/{row['audition_id']}/audio", headers={"Range": "bytes=0-99"})
    assert response.status_code == 206 and len(response.content) == 100
    assert client.get(f"/api/auditions/{uuid4()}").status_code == 404
    # Voice-only samples never crowd out conversation comparisons.
    assert client.get("/api/auditions").json()["items"] == []


class ConversationProvider(ReadingProvider):
    def __init__(self):
        super().__init__()
        self.studio = Studio()

    def submit(self, body, *, client_request_id):
        if body["metadata"].get("podgen_recording_role"):
            self.requests.append(body)
            return self.studio.submit(body, client_request_id=client_request_id)
        stage = body["metadata"]["podgen_stage"]
        self.requests.append(deepcopy(body))
        data = payload(body)
        if stage == "plan":
            output = proposal(
                dict(
                    material_catalog=data["material_catalog"],
                    speaker_labels=[s["label"] for s in data["assignment"]["speakers"]],
                ),
                stage,
            )
            output.pop("limitations", None)
            own = output["plan"]
            for act in own["acts"]:
                act.pop("limitations_to_voice", None)
            own["duration_strategy"]["estimated_seconds_range"] = dict(min_seconds=81, max_seconds=99)
            own["ending"] = dict(
                last_moment="Друзья приехали заранее.",
                why_end_here="История завершена.",
                promises_to_close=[],
            )
            output = answer_requested_selection(output, body)
        elif stage == "plan-qualifications":
            output = {"findings": []}
        elif stage.startswith("plan-review"):
            output = dict(
                decision="accept",
                decision_reason="Offline separate plan inspection.",
                listener_answer="The story is supported.",
                strengths=[],
                findings=[],
                research_requests=[],
                duration_note="No timed reading.",
            )
        else:
            fact = stage.startswith("fact-review")
            script = dict(
                utterances=[
                    {k: v for k, v in r.items() if k != "index"} for r in data["script"]["utterances"]
                ]
            )
            context = data["audit_context"]
            output = report(
                script,
                fact=fact,
                context=context,
                source_id=context["packet_evidence_index"][0]["evidence_id"] if fact else "B1",
            )
            if fact:
                for area in output["audit"]["areas"]:
                    if area["status"] == "unchecked":
                        area.update(
                            status="not_applicable", explanation="No such claim in this synthetic fixture."
                        )
        serialized = author_response(body, output)
        from jsonschema import Draft202012Validator

        errors = list(
            Draft202012Validator(body["text"]["format"]["schema"]).iter_errors(json.loads(serialized))
        )
        assert not errors, [(list(e.path), e.message) for e in errors]
        return WireReply(
            json.dumps(
                dict(
                    id="resp_offline_" + stage,
                    status="completed",
                    model=body["model"],
                    metadata=body["metadata"],
                    output=[
                        dict(
                            type="message",
                            role="assistant",
                            content=[dict(type="output_text", text=serialized)],
                        )
                    ],
                    usage=dict(input_tokens=100, output_tokens=100),
                ),
                ensure_ascii=False,
            ).encode()
        )


def test_conversation_admission_native_recording_readings_audio_and_reuse(
    web, repo, scope, producer, monkeypatch
):
    client, store, config, _ = web
    production, *_ = setup_episode(repo, scope, producer, monkeypatch, hosts=ShowHosts.model_validate(HOSTS))
    p = Preset("duo", "Duo", production)
    config.presets[p.id] = p
    c = cast(p)
    body = AuditionInput(preset_id=p.id, preset_hash=p.fingerprint, audience="Взрослые слушатели", cast=c)
    auditions = client.app.state.auditions
    row = prepare(auditions, config, body, Voices())
    assert row["prepared"]["command"]["recording"]["hosts"]["hosts"][0]["speaker_id"] == "host-1"
    assert prepare(auditions, config, body, Voices())["audition_id"] == row["audition_id"]
    auditions.enqueue(row["audition_id"], row["prepared"]["manifest_hash"], True)
    job = auditions.claim()
    models, speech = ConversationProvider(), Speech()
    execute(auditions, job, paid=True, model_provider=lambda _: models, audio_transport=speech)
    done = auditions.get(row["audition_id"])
    assert done["status"] == "completed", done["error_code"]
    assert float(done["result"]["cost"]["text_usd"]) > 0
    assert any(b["metadata"]["podgen_stage"] == "plan-qualifications" for b in models.requests)
    assert any(b["metadata"]["podgen_stage"].startswith("reader-review") for b in models.requests)
    assert any(b["metadata"]["podgen_stage"].startswith("fact-review") for b in models.requests)
    assert [line["speaker"] for line in done["result"]["utterances"][:2]] == [
        c.hosts[1].name,
        c.hosts[0].name,
    ]
    before = len(models.requests), len(speech.calls)
    execute(auditions, job, paid=True, model_provider=lambda _: models, audio_transport=speech)
    assert before == (len(models.requests), len(speech.calls))
    assert client.get(f"/api/auditions/{row['audition_id']}/audio").status_code == 200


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
    job = auditions.claim()

    class Unknown:
        calls = 0

        def submit(self, *args):
            self.calls += 1
            raise RuntimeError("connection disappeared after dispatch")

    transport = Unknown()
    with pytest.raises(RuntimeError):
        execute(auditions, job, paid=True, audio_transport=transport)
    with auditions.repo.database.transaction() as tx:
        auditions.recover(tx)
    assert auditions.get(row["audition_id"])["status"] == "interrupted"
    assert auditions.claim() is None
    auditions.enqueue(row["audition_id"], row["prepared"]["manifest_hash"], True)
    job = auditions.claim()
    with pytest.raises(ContractError, match="voice_sample_outcome_unknown"):
        execute(auditions, job, paid=True, audio_transport=transport)
    assert transport.calls == 1
    assert client.get(f"/api/auditions/{row['audition_id']}/audio").status_code == 409


def test_revocation_prevents_catalog_publication_and_queued_dispatch(web, monkeypatch):
    from podgen.domain.errors import AccessDenied
    from podgen.persistence.database import query

    client, store, config, _ = web
    auditions = client.app.state.auditions
    p = config.presets["local"]
    row = prepare_voice(auditions, config, p.id, p.fingerprint, "fresh", Voices())
    auditions.enqueue(row["audition_id"], row["prepared"]["manifest_hash"], True)
    job = auditions.claim()
    with store.repo.database.transaction() as tx:
        query(
            tx,
            "DELETE FROM project_members WHERE project_id=:p AND actor_id=:a",
            p=store.project,
            a=store.repo.actor_id,
        )
    speech = Speech()
    with pytest.raises(AccessDenied):
        execute(auditions, job, paid=True, audio_transport=speech)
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
    web, repo, scope, producer, monkeypatch
):
    production, *_ = setup_episode(repo, scope, producer, monkeypatch, hosts=ShowHosts.model_validate(HOSTS))
    c = default_cast(Preset("duo", "Duo", production))
    prose = " ".join([c.relationship, *[h.manner for h in c.hosts]])
    assert all(h.display_name not in prose for h in production.hosts.hosts)
    assert c.relationship_preset == "colleagues"
    assert {h.manner_preset for h in c.hosts} == {"thoughtful", "curious"}


def test_concurrent_audition_preparation_has_one_exact_quote_and_manifest(web):
    client, _, config, _ = web
    preset = config.presets["local"]
    body = AuditionInput(
        preset_id=preset.id, preset_hash=preset.fingerprint, audience="Adults", cast=cast(preset)
    )
    auditions = client.app.state.auditions

    def attempt(_):
        try:
            return prepare(auditions, config, body, Voices())
        except Conflict as error:
            assert error.code == "evaluation_run_busy"
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, range(2)))
    replay = prepare(auditions, config, body, Voices())
    assert any(results)
    for result in results:
        if result is not None:
            assert result["audition_id"] == replay["audition_id"]
            assert result["prepared"] == replay["prepared"]
    assert len(auditions.list()) == 1
