from concurrent.futures import ThreadPoolExecutor
from datetime import date
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event

from podgen.domain.errors import Conflict
from podgen.episodes.production.journal import ProductionJournal
from podgen.persistence.database import one, query
from podgen.web import content
from podgen.web.worker import Worker


def create_episode(web, show_body):
    client, store, _, _ = web
    show = client.post("/api/shows", json=show_body)
    assert show.status_code == 201, show.text
    value = show.json()
    body = dict(
        run_id=str(uuid4()),
        show_id=value["id"],
        show_revision=value["revision"],
        topic="Почему это произошло? 🧭",
        minutes=30,
        knowledge_cutoff=date.today().isoformat(),
    )
    response = client.post("/api/episodes", json=body)
    assert response.status_code == 201, response.text
    return body, response.json()


def test_existing_show_uses_current_brief_for_a_new_episode_without_changing_preset(web, show_body):
    from podgen.episodes.production import dossier
    from podgen.episodes.production.topic import initial_research_id
    from podgen.research.hosted.journal import ResearchJournal
    from podgen.web.config import Preset
    from tests import FIXTURES

    client, store, installation, production = web
    original = (FIXTURES / "episode-research-v1.md").read_text()
    settings = production.settings.model_copy(update={"research_instructions": original})
    preset = Preset("stock", "Stock", production.model_copy(update={"settings": settings}))
    installation.presets[preset.id] = preset
    show = dict(show_body, preset_id=preset.id, preset_hash=preset.fingerprint)
    body, first = create_episode(web, show)
    row = ProductionJournal(store.repo, store.project, UUID(body["run_id"])).read()
    episode = production.model_validate(row["configuration"])
    child = ResearchJournal(store.repo, store.project, initial_research_id(episode))
    manifest = child.get("manifest")
    assert episode.settings.research_instructions == original
    assert manifest["config"]["instructions"] == dossier.instructions(dossier.CURRENT)
    assert client.post("/api/episodes", json=body).json() == first
    assert child.get("manifest") == manifest
    assert preset.fingerprint == show["preset_hash"]


def test_show_persistence_revision_and_stale_write(web, show_body):
    client, store, *_ = web
    initial = client.post("/api/shows", json=show_body).json()
    edited = dict(show_body, name="New name", expected_revision=initial["revision"])
    changed = client.put(f"/api/shows/{initial['id']}", json=edited)
    assert changed.status_code == 200 and changed.json()["revision"] == 2
    assert client.put(f"/api/shows/{initial['id']}", json=edited).status_code == 409
    with store.repo.database.read_transaction() as tx:
        revisions = (
            query(
                tx,
                """SELECT payload->>'name' FROM web_show_revisions
                          WHERE project_id=:p AND show_id=:s ORDER BY revision""",
                p=store.project,
                s=UUID(initial["id"]),
            )
            .scalars()
            .all()
        )
    assert revisions == ["Decoded", "New name"]
    assert client.get("/api/shows").json()[0]["name"] == "New name"


def test_preparation_replays_and_show_change_never_mutates_episode(web, show_body):
    client, store, *_ = web
    body, first = create_episode(web, show_body)
    assert first["status"] == "prepared"
    assert client.post("/api/episodes", json=body).json() == first
    row = ProductionJournal(store.repo, store.project, UUID(body["run_id"])).read()
    assert row["configuration"]["audience"] == show_body["audience"]
    client.put(f"/api/shows/{body['show_id']}", json=dict(show_body, audience="Experts", expected_revision=1))
    assert client.post("/api/episodes", json=body).status_code == 201
    assert client.post("/api/episodes", json=dict(body, topic="Changed")).status_code == 409
    assert client.get(f"/api/episodes/{body['run_id']}").json()["show_revision"] == 1


def test_extra_options_and_oversize_semantics_are_rejected(web, show_body):
    client = web[0]
    assert client.post("/api/shows", json=dict(show_body, name="x" * 201)).status_code == 422
    assert client.post("/api/shows", json=dict(show_body, strict=True)).status_code == 422
    assert client.get("/api/shows").json() == []


def test_session_contains_no_credentials_and_cross_origin_actions_are_denied(web, show_body):
    client = web[0]
    session = client.get("/api/session")
    assert session.headers["cache-control"] == "no-store"
    assert not any(key in session.text for key in ("database_url", "credential_env", "TEST_RESEARCH_KEY"))
    assert (
        client.post("/api/shows", json=show_body, headers={"Origin": "https://evil.example"}).status_code
        == 403
    )
    assert client.post("/api/shows", json=show_body, headers={"X-Podgen-CSRF": "wrong"}).status_code == 403
    assert client.get("/api/session", headers={"Host": "evil.example"}).status_code == 403


def test_foreign_episode_and_withdrawn_membership_are_unavailable(web, show_body):
    client, store, *_ = web
    _, own = create_episode(web, show_body)
    foreign = uuid4()
    assert client.get(f"/api/episodes/{foreign}").status_code == 404
    assert client.get(f"/api/episodes/{foreign}/history").status_code == 404
    with store.repo.database.transaction() as tx:
        query(
            tx,
            "DELETE FROM project_members WHERE project_id=:p AND actor_id=:a",
            p=store.project,
            a=store.repo.actor_id,
        )
    assert client.get(f"/api/episodes/{own['run_id']}").status_code == 404
    assert client.get("/api/shows").status_code == 404
    assert client.get("/api/session").status_code == 404


def test_archive_restore_and_search_are_server_side_before_pagination(web, show_body):
    client, store, *_ = web
    body, first = create_episode(web, show_body)
    with store.repo.database.transaction() as tx:
        for _index in range(60):
            query(
                tx,
                """INSERT INTO episode_production_runs(project_id,run_id,actor_id,configuration,
              configuration_hash,status) VALUES(:p,:r,:a,CAST(:config AS jsonb),'test','prepared')""",
                p=store.project,
                r=uuid4(),
                a=store.repo.actor_id,
                config='{"topic":"Other episode","target_seconds":1800}',
            )
    page = client.get("/api/episodes").json()
    assert len(page["items"]) == 50 and page["next_cursor"]
    second = client.get("/api/episodes", params={"before": page["next_cursor"]}).json()
    assert len(second["items"]) == 11
    assert not set(e["run_id"] for e in page["items"]) & set(e["run_id"] for e in second["items"])
    found = client.get("/api/episodes", params={"search": "🧭"}).json()
    assert [e["run_id"] for e in found["items"]] == [body["run_id"]]
    assert client.put(f"/api/episodes/{first['run_id']}/archive", json={"archived": True}).status_code == 200
    assert not client.get("/api/episodes", params={"show": body["show_id"]}).json()["items"]
    assert client.get("/api/episodes", params={"category": "archived"}).json()["items"][0]["archived"]
    assert client.put(f"/api/episodes/{first['run_id']}/archive", json={"archived": False}).status_code == 200


def test_command_idempotency_even_after_state_changes_and_concurrent_submission(web, show_body):
    client, store, *_ = web
    body, episode = create_episode(web, show_body)
    action = dict(
        command_id=str(uuid4()),
        operation="run",
        expected_revision=episode["revision"],
        reason="Start production",
        candidate_ids=[],
    )
    path = f"/api/episodes/{body['run_id']}/commands"
    response = client.post(path, json=action)
    assert response.status_code == 202, response.text
    ProductionJournal(store.repo, store.project, UUID(body["run_id"])).request("paused")
    assert client.post(path, json=action).json() == response.json()
    assert client.post(path, json=dict(action, reason="Changed")).status_code == 409

    # Exercise the unique active-command invariant using simultaneous transactions.
    def enqueue(_):
        try:
            store.enqueue(uuid4(), UUID(body["run_id"]), "run", {"reason": "concurrent"})
            return "queued"
        except Conflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(enqueue, range(2))) == ["conflict", "conflict"]


def test_worker_claim_only_once_preserves_failure_and_requires_explicit_retry(web, show_body):
    _, store, *_ = web
    body, _ = create_episode(web, show_body)
    identity = UUID(body["run_id"])
    job = store.enqueue(uuid4(), identity, "run", {"expected_revision": 0})
    worker = Worker(store, executor=lambda *a, **kw: None)
    claimed = worker.claim()
    assert claimed["command_id"] == job["command_id"]
    assert worker.claim() is None
    worker.finish(claimed, "interrupted", "worker_interrupted")
    assert worker.claim() is None
    retry = store.enqueue(uuid4(), identity, "resume", {"expected_revision": 0})
    assert worker.claim()["command_id"] == retry["command_id"]


def test_range_playback_and_version_bound_download(web, show_body, monkeypatch, tmp_path):
    client, store, *_ = web
    body, e = create_episode(web, show_body)
    journal = ProductionJournal(store.repo, store.project, UUID(body["run_id"]))
    claimed = journal.claim()
    journal.transition(
        claimed["epoch"], {"audio_acceptance": {"reason": "Listened"}}, "assembled", "accepted"
    )
    path = tmp_path / "master.wav"
    path.write_bytes(b"RIFF" + bytes(range(256)) * 100)
    import hashlib

    from podgen.domain.contracts.common import BlobRef

    blob = BlobRef(
        storage_key="test",
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        byte_length=path.stat().st_size,
        media_type="audio/wav",
    )
    monkeypatch.setattr(content, "media_path", lambda *args: (path, blob))
    revision = journal.read()["revision"]
    base = f"/api/episodes/{e['run_id']}/audio?revision={revision}"
    response = client.get(base, headers={"Range": "bytes=4-19"})
    assert response.status_code == 206 and response.content == path.read_bytes()[4:20]
    assert response.headers["content-range"] == f"bytes 4-19/{path.stat().st_size}"
    assert client.head(base).headers["content-length"] == str(path.stat().st_size)
    assert "attachment" in client.get(base + "&download=true").headers["content-disposition"]
    assert client.get(base.replace(f"revision={revision}", "revision=0")).status_code == 409
    assert (
        client.get(f"/api/episodes/{e['run_id']}/download/acceptance?revision={revision}").json()["reason"]
        == "Listened"
    )


def test_library_reads_no_archive_bodies_and_constant_sql_count(web, show_body):
    client, store, *_ = web
    create_episode(web, show_body)
    statements = []

    def record(conn, cursor, statement, parameters, context, many):
        statements.append(statement)

    event.listen(store.repo.database.engine, "before_cursor_execute", record)
    try:
        response = client.get("/api/episodes")
    finally:
        event.remove(store.repo.database.engine, "before_cursor_execute", record)
    assert response.status_code == 200, response.text
    assert len(statements) <= 4
    assert not any("execution_objects" in s or "runtime_records" in s for s in statements)


def test_show_creation_is_idempotent_and_conflicting_identity_is_rejected(web, show_body):
    client = web[0]
    body = dict(show_body, show_id=str(uuid4()))
    first = client.post("/api/shows", json=body)
    assert first.status_code == 201
    assert client.post("/api/shows", json=body).json() == first.json()
    assert client.post("/api/shows", json=dict(body, name="Different")).status_code == 409
    assert len(client.get("/api/shows").json()) == 1


def test_worker_is_fenced_and_restart_exposes_interruption(web, show_body):
    _, store, *_ = web
    body, _ = create_episode(web, show_body)
    job = store.enqueue(uuid4(), UUID(body["run_id"]), "run", {"expected_revision": 0})
    first = Worker(store)
    first.claim()  # Simulate a process stopping after claiming but before a durable outcome.
    first.start()
    second = Worker(store)
    try:
        with pytest.raises(Conflict, match="already_running"):
            second.start()
        with store.repo.database.read_transaction() as tx:
            saved = one(
                tx,
                "SELECT status,error_code FROM web_commands WHERE project_id=:p AND command_id=:id",
                p=store.project,
                id=job["command_id"],
            )
        assert dict(saved) == {"status": "interrupted", "error_code": "worker_interrupted"}
    finally:
        first.close()


def test_preparation_recovers_when_parent_was_saved_before_child_preparation(web, show_body, monkeypatch):
    from podgen.episodes.production import prepare as production_prepare

    client, store, *_ = web
    original = production_prepare.prepare_research
    called = []

    def fail_once(*args, **kwargs):
        called.append(True)
        if len(called) == 1:
            raise OSError("Simulated interrupted child preparation")
        return original(*args, **kwargs)

    monkeypatch.setattr(production_prepare, "prepare_research", fail_once)
    show = client.post("/api/shows", json=show_body).json()
    body = dict(
        run_id=str(uuid4()),
        show_id=show["id"],
        show_revision=1,
        topic="An interrupted preparation",
        minutes=30,
        knowledge_cutoff=date.today().isoformat(),
    )
    with pytest.raises(OSError):
        client.post("/api/episodes", json=body)
    assert ProductionJournal(store.repo, store.project, UUID(body["run_id"])).read()["status"] == "prepared"
    response = client.post("/api/episodes", json=body)
    assert response.status_code == 201, response.text
    assert len(called) == 2


def test_pause_after_queueing_vetoes_dispatch_without_a_false_failure(web, show_body):
    from podgen.web.commands import execute

    client, store, *_ = web
    body, episode = create_episode(web, show_body)
    base = f"/api/episodes/{body['run_id']}"
    response = client.post(
        base + "/commands",
        json=dict(
            command_id=str(uuid4()),
            operation="run",
            expected_revision=episode["revision"],
            reason="Start",
            candidate_ids=[],
        ),
    )
    assert response.status_code == 202
    assert client.post(base + "/pause").status_code == 200
    worker = Worker(store)
    job = worker.claim()
    # No paid transport or credential is needed to adopt the later pause.
    execute(store.repo, store.project, job, paid=False)
    worker.finish(job, "succeeded")
    state = client.get(base).json()
    assert state["status"] == "paused" and state["desired_state"] == "paused"
    assert state["command_status"] == "succeeded" and state["command_error"] is None
