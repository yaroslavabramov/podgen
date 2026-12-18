from uuid import UUID, uuid4

from podgen.episodes.production.journal import ProductionJournal
from podgen.episodes.production.prepare import prepare
from podgen.web.casting.compilation import compile_production
from podgen.web.config import Preset
from podgen.writing.hosts import ShowHosts
from podgen.writing.recording import RecordingSpec, data
from tests.episode_production_support import setup_episode
from tests.support.dialogue_recording import HOSTS


def test_web_dialogue_pins_cast_and_title_across_role_changes_and_replay(
    web, repo, scope, producer, monkeypatch, show_body
):
    client, store, config, _ = web
    production, *_ = setup_episode(repo, scope, producer, monkeypatch, hosts=ShowHosts.model_validate(HOSTS))
    preset = Preset("dialogue", "Recording", production)
    config.presets[preset.id] = preset
    show = dict(show_body, preset_id=preset.id, preset_hash=preset.fingerprint, name="Дело было так")
    show_id = client.post("/api/shows", json=show).json()["id"]
    body = dict(
        run_id=str(uuid4()),
        show_id=show_id,
        show_revision=1,
        topic="Пенициллин",
        minutes=6,
        knowledge_cutoff="2026-12-02",
    )

    def create(request):
        response = client.post("/api/episodes", json=request)
        assert response.status_code == 201, response.text
        return ProductionJournal(repo, store.project, UUID(request["run_id"])).read()["configuration"][
            "hosts"
        ]

    first = create(body)
    assert data({}, RecordingSpec(hosts=first))["show_title"] == show["name"]
    assert create(dict(body, run_id=str(uuid4()), storyteller_id="host-1")) == first
    swapped = create(dict(body, run_id=str(uuid4()), storyteller_id="host-2"))
    assert swapped["revision_id"] != first["revision_id"]
    assert swapped["situation"] != first["situation"]
    assert [h["role"] for h in swapped["hosts"]] == ["listener", "teller"]
    for original, current in zip(first["hosts"], swapped["hosts"], strict=True):
        for field in ("speaker_id", "character", "display_name", "voice_id"):
            assert original[field] == current[field]
        assert bool(current["knowledge_boundary"]) == (current["role"] == "listener")
    renamed = "Другая история"
    assert (
        client.put("/api/shows/" + show_id, json=dict(show, name=renamed, expected_revision=1)).status_code
        == 200
    )
    second = create(dict(body, show_revision=2, run_id=str(uuid4())))
    assert second["show_title"] == renamed and second["revision_id"] != first["revision_id"]
    assert create(body) == first

    # An old run whose parent was saved before the web membership was written.
    old_id = uuid4()
    old = compile_production(
        preset,
        dict(audience=show["audience"]),
        run_id=old_id,
        topic=body["topic"],
        minutes=body["minutes"],
        cutoff=body["knowledge_cutoff"],
    )
    prepare(repo, store.project, old)
    retained = create(dict(body, run_id=str(old_id)))
    assert retained == old.hosts.model_dump(mode="json")
    assert "show_title" not in retained and "show_title" not in data({}, RecordingSpec(hosts=retained))


def test_start_honors_a_cast_prepared_before_the_storyteller_fix(
    web, repo, scope, producer, monkeypatch, show_body
):
    from podgen.web import episode_preparation
    from podgen.web.casting.compilation import default_cast

    client, store, config, _ = web
    production, *_ = setup_episode(repo, scope, producer, monkeypatch, hosts=ShowHosts.model_validate(HOSTS))
    preset = Preset("dialogue", "Recording", production)
    config.presets[preset.id] = preset
    show = client.post(
        "/api/shows", json=dict(show_body, preset_id=preset.id, preset_hash=preset.fingerprint)
    ).json()
    body = dict(
        run_id=str(uuid4()),
        show_id=show["id"],
        show_revision=1,
        topic="Penicillin",
        minutes=6,
        knowledge_cutoff="2026-12-02",
        storyteller_id="host-1",
    )

    def previous_compiler(preset, show, **options):
        return compile_production(preset, dict(show, cast=default_cast(preset)), **options)

    with monkeypatch.context() as previous:
        previous.setattr(episode_preparation, "compile_production", previous_compiler)
        assert client.post("/api/episodes", json=body).status_code == 201
    journal = ProductionJournal(repo, store.project, UUID(body["run_id"]))
    prepared = journal.read()["configuration"]
    assert prepared["hosts"]["hosts"][0]["character"] != production.hosts.hosts[0].character
    assert client.post("/api/episodes/start", json=dict(body, storyteller_id="host-2")).status_code == 409
    assert client.post("/api/episodes/start", json=body).status_code == 202
    assert journal.read()["configuration"] == prepared
