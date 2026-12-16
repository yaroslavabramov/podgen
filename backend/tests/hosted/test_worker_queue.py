"""Two real PostgreSQL consumers. No provider calls or network backends."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

import pytest

from podgen.domain.errors import Conflict
from podgen.episodes.production.journal import ProductionJournal
from podgen.web.auditions.store import Auditions, confirmation
from podgen.web.commands import pause
from podgen.web.jobs import AUDITIONS, COMMANDS, LeaseLost
from podgen.web.store import WebStore
from podgen.web.worker import Worker, available
from tests.support.web_worker import expire, local_queue, running, saved


@pytest.fixture
def store(repo, scope):
    return WebStore(repo, scope[0])


def prepare(store, operator):
    config = operator.config.model_copy(update={"run_id": uuid4()})
    journal = ProductionJournal(store.repo, store.project, config.run_id)
    journal.prepare(config)
    return journal


def enqueue(store, journal, action="run"):
    return store.enqueue(
        uuid4(),
        journal.run_id,
        action,
        {"expected_revision": journal.read()["revision"]},
    )


def preview(store):
    auditions = Auditions(store)
    job = auditions.insert(uuid4(), "a", "s", {}, {"manifest_hash": "m"})
    return auditions, auditions.enqueue(job["audition_id"], "m", True, available=lambda tx: True)


def test_dual_consumers_claim_once_and_only_reap_expired_leases(store, operator):
    job = enqueue(store, prepare(store, operator))
    second = enqueue(store, prepare(store, operator))
    queues = [local_queue(store), local_queue(store)]
    with ThreadPoolExecutor(max_workers=2) as threads:
        claimed = list(threads.map(lambda q: q.claim(), queues))
    assert claimed.count(None) == 1
    first = next(value for value in claimed if value)
    assert first["command_id"] == job["command_id"]
    q, other = queues
    assert other.claim() is None
    assert q.renew([first]) == []
    assert other.next_delay({COMMANDS}) > 0
    assert saved(q, first)["status"] == "running"
    expire(q, first)
    assert q.renew([first]) == [first]
    with pytest.raises(LeaseLost):
        q.finish(first, "succeeded")
    other.next_delay({COMMANDS})
    assert saved(q, first)["status"] == "interrupted"
    assert other.claim()["command_id"] == second["command_id"]
    with pytest.raises(LeaseLost):
        q.finish(first, "failed")


def test_renewed_preview_requires_new_confirmation_and_rejects_old_owner(store):
    q = local_queue(store)
    auditions, row = preview(store)
    identity = row["audition_id"]
    assert auditions.enqueue(identity, "m", False, available=lambda tx: False) == row
    cancelled = auditions.cancel(identity)
    assert cancelled == auditions.cancel(identity) and q.claim(AUDITIONS) is None
    with pytest.raises(Conflict, match="quote_changed"):
        auditions.enqueue(identity, "m", True, available=lambda tx: True)
    approval = confirmation(cancelled)
    auditions.enqueue(identity, approval, True, available=lambda tx: True)
    stale = q.claim(AUDITIONS)
    with pytest.raises(Conflict, match="not_queued"):
        auditions.cancel(identity)
    expire(q, stale)
    q.next_delay({AUDITIONS})
    interrupted = auditions.get(identity)
    assert interrupted["status"] == "interrupted"
    with pytest.raises(Conflict, match="quote_changed"):
        auditions.enqueue(identity, approval, True, available=lambda tx: True)
    auditions.enqueue(identity, confirmation(interrupted), True, available=lambda tx: True)
    current = q.claim(AUDITIONS)
    assert stale["claim_token"] != current["claim_token"]
    with pytest.raises(LeaseLost):
        q.progress(stale, "recording")
    with pytest.raises(LeaseLost):
        q.finish(stale, "completed", result={"late": True})
    q.progress(current, "writing")
    assert auditions.get(identity)["result"] == dict(phase="writing")
    q.finish(current, "completed", result={"fresh": True})
    assert auditions.get(identity)["result"] == {"fresh": True}


def test_delayed_poll_yields_capacity_and_pause_cancels_wakeup(store, operator):
    q = local_queue(store)
    journal = prepare(store, operator)
    original = enqueue(store, journal)
    job = q.claim()
    row = journal.claim()
    waiting = journal.transition(row["epoch"], row["progress"], "research", "waiting")
    q.finish(job, "succeeded", result=waiting)
    queued = saved(q, original)
    assert queued["resume_revision"] == waiting["revision"]
    assert queued["payload"] == original["payload"]
    assert q.claim() is None
    second = enqueue(store, prepare(store, operator))
    assert q.claim()["command_id"] == second["command_id"]
    assert pause(store, journal.run_id)["status"] == "paused"
    assert saved(q, job)["status"] == "cancelled"


def test_old_lease_cannot_publish_even_if_episode_epoch_is_unchanged(store, operator):
    q = local_queue(store)
    journal = prepare(store, operator)
    enqueue(store, journal)
    job = q.claim()
    worker = ProductionJournal(
        store.repo, store.project, journal.run_id, lease_guard=lambda tx: q.fence(tx, job)
    )
    row = worker.claim()
    expire(q, job)
    with pytest.raises(LeaseLost):
        worker.transition(row["epoch"], row["progress"], "writing", "running")
    assert journal.read()["revision"] == row["revision"]


def test_worker_advertises_enabled_lanes_and_drains_in_flight_calls(store, operator):
    entered, pending, release = Event(), Event(), Event()
    q = local_queue(store, lease_seconds=1)

    def execute(*args, **kwargs):
        entered.set()
        assert release.wait(6)
        return {"status": "assembled"}

    def audition(*args, **kwargs):
        pending.set()
        return {"master": "test"}

    assert not available(store)
    with running(Worker(q, executor=execute, audition_executor=audition)) as worker:
        assert available(store) and available(store, preview=True)
        job = enqueue(store, prepare(store, operator))
        try:
            assert entered.wait(3)
            _, short = preview(store)
            assert pending.wait(3)
            worker.stop()
            # The worker must keep renewing an active lease during graceful shutdown.
            assert not release.wait(1.2)
            assert saved(q, job)["status"] == "running"
        finally:
            release.set()
    assert not available(store) and not available(store, preview=True)
    assert saved(q, job)["status"] == "succeeded"
    assert saved(q, short)["status"] == "completed"


@pytest.mark.parametrize("invalid_poll", [False, True])
def test_research_poll_releases_capacity_and_never_resubmits(store, operator, monkeypatch, invalid_poll):
    from podgen.episodes.production import providers
    from podgen.episodes.production.topic import initial_research_id
    from podgen.persistence.database import query
    from podgen.research.hosted.journal import ResearchJournal
    from podgen.research.hosted.transport import Response
    from tests.hosted_research_support import Provider, response

    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture")
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    provider = Provider(response(), Response(200, {}, b"{}") if invalid_poll else response(), response())
    monkeypatch.setattr(providers, "research_provider", lambda _: provider)
    journal = prepare(store, operator)
    config = type(operator.config).model_validate(journal.read()["configuration"])
    child = ResearchJournal(store.repo, store.project, initial_research_id(config))
    assert not child.get("manifest")
    q = local_queue(store)
    worker = Worker(q)
    job = enqueue(store, journal)
    worker.execute(q.claim())
    first = saved(q, job)
    assert first["status"] == "queued", first["error_code"]
    assert child.get("manifest") and q.claim() is None
    assert [action for action, _ in provider.calls] == ["submit"]
    with q.database.transaction() as tx:
        query(
            tx,
            "UPDATE web_commands SET available_at=now() WHERE project_id=:p AND command_id=:id",
            p=store.project,
            id=job["command_id"],
        )
    current = q.claim()
    assert current["resume_revision"] == first["resume_revision"]
    worker.execute(current)
    latest = saved(q, job)
    if invalid_poll:
        assert latest["status"] == "failed"
        assert latest["error_code"] == "episode_research_invalid_poll_response"
        assert journal.read()["status"] == "needs_attention" and q.claim() is None
        assert child.get("exchange:2:receipt")
        job = enqueue(store, journal, "resume")
        worker.execute(q.claim())
        assert saved(q, job)["status"] == "queued"
        assert [action for action, _ in provider.calls] == ["submit", "get", "get"]
        assert len(journal.read()["progress"]["research_jobs"]) == 1
        pause(store, journal.run_id)
        return
    assert latest["status"] == "queued" and latest["resume_revision"] > current["resume_revision"]
    assert latest["payload"] == job["payload"] and latest["fingerprint"] == job["fingerprint"]
    assert [action for action, _ in provider.calls] == ["submit", "get"]
    assert child.get("exchange:2:receipt")
    assert len(journal.read()["progress"]["research_jobs"]) == 1
    pause(store, journal.run_id)
    assert saved(q, job)["status"] == "cancelled"


def test_repeated_pause_invalidates_a_claimed_resume(store, operator):
    q = local_queue(store)
    journal = prepare(store, operator)
    assert pause(store, journal.run_id)["status"] == "paused"
    resumed = enqueue(store, journal, "resume")
    active = q.claim()
    assert pause(store, journal.run_id)["revision"] > resumed["payload"]["expected_revision"]
    worker = Worker(q)
    worker.execute(active)
    assert journal.read()["desired_state"] == "paused"
    assert saved(q, resumed)["status"] == "succeeded"


def test_pause_between_preflight_and_native_claim_is_settled(store, operator, monkeypatch):
    from podgen.episodes.production import providers

    journal = prepare(store, operator)
    original = enqueue(store, journal)
    q = local_queue(store)
    monkeypatch.setattr(providers, "credentials", lambda *_: pause(store, journal.run_id))
    monkeypatch.setattr(providers, "research_provider", lambda _: None)
    worker = Worker(q)
    worker.execute(q.claim())
    assert saved(q, original)["status"] == "succeeded"
    assert journal.read()["status"] == "paused"


def test_separate_local_process_advertises_only_enabled_commands(store, tmp_path):
    import json
    import subprocess
    import sys
    from time import monotonic, sleep

    file = tmp_path / "worker.json"
    file.write_text(
        json.dumps(
            dict(
                database_url=store.repo.database.engine.url.render_as_string(hide_password=False),
                project=str(store.project),
                actor=str(store.repo.actor_id),
                objects=str(store.repo.objects.root),
            )
        )
    )
    process = subprocess.Popen([sys.executable, "-m", "podgen.web_worker_cli", "--config", str(file)])
    try:
        deadline = monotonic() + 12
        while process.poll() is None and not available(store, paid=False) and monotonic() < deadline:
            sleep(0.05)
        assert process.poll() is None and available(store, paid=False)
        assert not available(store) and not available(store, preview=True)
    finally:
        if process.poll() is None:
            process.terminate()
        try:
            process.wait(8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            raise
        file.unlink()
    assert process.returncode == 0 and not available(store, paid=False)


def test_reconnect_rescans_committed_rows_even_when_notification_was_lost(store, operator, monkeypatch):
    from types import SimpleNamespace

    from podgen.web.jobs import notifications

    q = local_queue(store, previews=False)
    journal = prepare(store, operator)
    client = notifications.psycopg
    disconnect, reconnecting, release, received = Event(), Event(), Event(), Event()
    attempts, calls = [], []

    class BrokenFirstSession:
        def __init__(self, connection):
            self.session = connection

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.session.close()

        def execute(self, *args):
            return self.session.execute(*args)

        def notifies(self, *, timeout):
            if disconnect.wait(timeout):
                raise client.OperationalError("simulated lost notification session")
            return ()

    def connect(*args, **kwargs):
        attempts.append(True)
        if len(attempts) == 1:
            return BrokenFirstSession(client.connect(*args, **kwargs))
        reconnecting.set()
        assert release.wait(6)
        return client.connect(*args, **kwargs)

    def consume(_, __, job, **kwargs):
        calls.append(job["command_id"])
        received.set()
        return dict(status="assembled")

    monkeypatch.setattr(notifications, "psycopg", SimpleNamespace(connect=connect, Error=client.Error))
    with running(Worker(q, executor=consume)) as worker:
        disconnect.set()
        try:
            assert reconnecting.wait(4)
            assert not worker.ready.is_set() and not available(store)
            job = enqueue(store, journal)
            assert not calls
        finally:
            release.set()
        assert received.wait(4)
    assert calls == [job["command_id"]]
    assert saved(q, job)["status"] == "succeeded"
