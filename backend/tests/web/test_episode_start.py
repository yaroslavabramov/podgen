"""One-click admission pins episode roles and admits exactly one durable production command."""

from uuid import UUID, uuid4

from podgen.episodes.production.journal import ProductionJournal
from podgen.persistence.database import query
from podgen.web.casting.compilation import default_cast
from podgen.web.config import Preset
from podgen.writing.hosts import ShowHosts
from tests.episode_production_support import setup_episode
from tests.support.dialogue_recording import HOSTS


def test_start_pins_selected_storyteller_and_replays_after_progress(
    web, repo, scope, producer, monkeypatch, show_body
):
    client, store, config, _ = web
    production, *_ = setup_episode(repo, scope, producer, monkeypatch, hosts=ShowHosts.model_validate(HOSTS))
    preset = Preset("pair", "Pair", production)
    config.presets[preset.id] = preset
    cast = default_cast(preset).model_dump(mode="json")
    cast["hosts"][0].update(manner="Tells dry jokes.", manner_preset=None)
    cast.update(relationship="They grew up together.", relationship_preset=None)
    show = client.post(
        "/api/shows", json=dict(show_body, preset_id=preset.id, preset_hash=preset.fingerprint, cast=cast)
    ).json()
    body = dict(
        run_id=str(uuid4()),
        show_id=show["id"],
        show_revision=show["revision"],
        topic="Why did this happen?",
        minutes=30,
        knowledge_cutoff="2026-12-02",
        storyteller_id="host-2",
        writing_max_cost_usd="10.00",
    )
    assert client.post("/api/episodes/start", json=dict(body, writing_max_cost_usd="0")).status_code == 422
    first = client.post("/api/episodes/start", json=body)
    assert first.status_code == 202, first.text
    assert first.json()["active"] and first.json()["command_status"] == "queued"
    journal = ProductionJournal(repo, scope[0], UUID(body["run_id"]))
    row = journal.read()
    assert row["configuration"]["settings"]["writing_max_cost_usd"] == "10.00"
    hosts = row["configuration"]["hosts"]["hosts"]
    assert {h["speaker_id"]: h["role"] for h in hosts} == {"host-1": "listener", "host-2": "teller"}
    assert [h["voice_id"] for h in hosts] == [h["voice_id"] for h in cast["hosts"]]
    assert [h["character"] for h in hosts] == [h["manner"] for h in cast["hosts"]]
    assert row["configuration"]["hosts"]["situation"] == cast["relationship"]
    assert client.get("/api/shows").json()[0]["cast"] == cast
    journal.transition(row["epoch"], row["progress"], "research", "running")
    again = client.post("/api/episodes/start", json=body)
    assert again.status_code == 202, again.text
    assert again.json()["command_id"] == first.json()["command_id"]
    assert client.post("/api/episodes/start", json=dict(body, storyteller_id="host-1")).status_code == 409
    assert client.post("/api/episodes/start", json=dict(body, writing_max_cost_usd="11")).status_code == 409
    with repo.database.read_transaction() as tx:
        assert (
            query(
                tx,
                "SELECT count(*) FROM web_commands WHERE project_id=:p AND run_id=:r",
                p=scope[0],
                r=UUID(body["run_id"]),
            ).scalar()
            == 1
        )


def test_disabled_start_does_not_prepare_or_queue_an_episode(web, show_body):
    client, _, config, _ = web
    show = client.post("/api/shows", json=show_body).json()
    config.enable_paid_actions = False
    body = dict(
        run_id=str(uuid4()),
        show_id=show["id"],
        show_revision=1,
        topic="Question",
        minutes=30,
        knowledge_cutoff="2026-12-02",
    )
    result = client.post("/api/episodes/start", json=body)
    assert result.status_code == 422 and result.json()["code"] == "paid_actions_disabled_on_this_installation"
    assert client.get("/api/episodes").json()["items"] == []


def test_one_click_is_consumed_by_worker_and_finishes_native_production(
    web, repo, scope, producer, monkeypatch, show_body
):
    import time

    from podgen.episodes.production import providers
    from podgen.web.worker import Worker
    from tests.support.web_worker import local_queue, running

    client, store, config, _ = web
    production, _, research, model, speech, _ = setup_episode(repo, scope, producer, monkeypatch)
    p = Preset("native", "Native", production)
    config.presets[p.id] = p
    monkeypatch.setattr(providers, "credentials", lambda *args: None)
    monkeypatch.setattr(providers, "research_provider", lambda _: research)
    monkeypatch.setattr(providers, "model_provider", lambda _: model)
    monkeypatch.setattr(providers, "audio_transport", lambda: speech)
    monkeypatch.setattr(providers, "recognition_transport", lambda _: None)
    show = client.post("/api/shows", json=dict(show_body, preset_id=p.id, preset_hash=p.fingerprint)).json()
    body = dict(
        run_id=str(production.run_id),
        show_id=show["id"],
        show_revision=1,
        topic="Why did this happen?",
        minutes=30,
        knowledge_cutoff="2026-12-02",
    )
    result = client.post("/api/episodes/start", json=body)
    assert result.status_code == 202
    with running(Worker(local_queue(store))):
        end = time.monotonic() + 60
        while time.monotonic() < end:
            row = client.get(f"/api/episodes/{production.run_id}").json()
            if row["command_status"] in ("succeeded", "failed"):
                break
            time.sleep(0.05)
        assert row["command_status"] == "succeeded", row
        assert row["status"] == "assembled"
        calls = len(research.calls), len(model.requests), len(speech.calls)
        assert all(calls)
        assert client.post("/api/episodes/start", json=body).status_code == 202
        time.sleep(0.05)
        assert calls == (len(research.calls), len(model.requests), len(speech.calls))


def test_concurrent_start_admits_one_command(web, show_body):
    from concurrent.futures import ThreadPoolExecutor

    client, store, config, _ = web
    show = client.post("/api/shows", json=show_body).json()
    body = dict(
        run_id=str(uuid4()),
        show_id=show["id"],
        show_revision=1,
        topic="Question",
        minutes=30,
        knowledge_cutoff="2026-12-02",
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: client.post("/api/episodes/start", json=body), range(2)))
    assert all(r.status_code == 202 for r in results), [(r.status_code, r.text) for r in results]
    assert results[0].json()["command_id"] == results[1].json()["command_id"]


def test_retry_after_queue_failure_reuses_preparation(web, show_body, monkeypatch):
    import pytest

    client, store, _, _ = web
    show = client.post("/api/shows", json=show_body).json()
    body = dict(
        run_id=str(uuid4()),
        show_id=show["id"],
        show_revision=1,
        topic="Question",
        minutes=30,
        knowledge_cutoff="2026-12-02",
    )
    enqueue = store.enqueue
    monkeypatch.setattr(
        store, "enqueue", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("queue unavailable"))
    )
    with pytest.raises(RuntimeError, match="queue unavailable"):
        client.post("/api/episodes/start", json=body)
    monkeypatch.setattr(store, "enqueue", enqueue)
    result = client.post("/api/episodes/start", json=body)
    assert result.status_code == 202, result.text
    assert result.json()["command_status"] == "queued"
    assert len(client.get("/api/episodes").json()["items"]) == 1
