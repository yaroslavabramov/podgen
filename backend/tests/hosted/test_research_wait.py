"""A scheduled research observation never opens the writing or recording stack."""

from dataclasses import dataclass
from uuid import uuid4

import pytest

from podgen.episodes.production import providers
from podgen.episodes.production.journal import ProductionJournal
from podgen.episodes.production.topic import initial_research_id
from podgen.persistence.database import query
from podgen.persistence.dependencies import DependencyLedger
from podgen.research.hosted.journal import ResearchJournal
from podgen.research.hosted.transport import Response
from podgen.web.commands import pause
from podgen.web.jobs import COMMANDS, CONTROL
from podgen.web.store import WebStore
from podgen.web.worker import Worker
from tests.hosted_research_support import Provider, response
from tests.support.web_worker import enqueue, expire, local_queue, prepare, saved


@dataclass
class Waiting:
    store: WebStore
    worker: Worker
    provider: Provider
    parent: ProductionJournal
    child: ResearchJournal
    job: dict

    def claim(self):
        queue = self.worker.queue
        with queue.database.transaction() as tx:
            query(
                tx,
                "UPDATE web_commands SET available_at=now() WHERE project_id=:p AND command_id=:id",
                p=self.store.project,
                id=self.job["command_id"],
            )
        assert queue.claim(COMMANDS) is None
        return queue.claim(CONTROL)


@pytest.fixture
def waiting(repo, scope, operator, monkeypatch):
    store = WebStore(repo, scope[0])
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture")
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    provider = Provider(response())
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

    return Waiting(store, worker, provider, journal, child, job)


@pytest.mark.parametrize("invalid_poll", [False, True])
def test_research_poll_releases_capacity_and_never_resubmits(waiting, monkeypatch, invalid_poll):
    store, worker, provider = waiting.store, waiting.worker, waiting.provider
    journal, child, job = waiting.parent, waiting.child, waiting.job
    provider.responses = iter([Response(200, {}, b"{}") if invalid_poll else response(), response()])
    q = worker.queue
    first = saved(q, job)
    current = waiting.claim()
    assert current["resume_revision"] == first["resume_revision"]
    # A timer is an observation of a known job. No model settings or
    # episode step can be necessary until the report arrives.
    before = journal.read()
    with monkeypatch.context() as check:
        check.setattr(providers, "credentials", lambda *args: pytest.fail("poll opened the studio"))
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
    assert latest["status"] == "queued" and latest["resume_revision"] == current["resume_revision"]
    assert journal.read() == before
    assert latest["payload"] == job["payload"] and latest["fingerprint"] == job["fingerprint"]
    assert [action for action, _ in provider.calls] == ["submit", "get"]
    assert child.get("exchange:2:receipt")
    assert len(journal.read()["progress"]["research_jobs"]) == 1
    pause(store, journal.run_id)
    assert saved(q, job)["status"] == "cancelled"


def test_paused_before_observing_never_contacts_provider(waiting):
    job = waiting.claim()
    pause(waiting.store, waiting.parent.run_id)
    waiting.worker.execute(job)
    assert waiting.parent.read()["status"] == "paused"
    assert [kind for kind, _ in waiting.provider.calls] == ["submit"]
    assert waiting.child.head()["exchanges"] == 1


def test_expiry_during_get_keeps_receipt_but_cannot_reschedule(waiting, monkeypatch):
    job = waiting.claim()
    queue = waiting.worker.queue
    fresh = response(steps=[{"progress": 1}])

    def late(*args):
        expire(queue, job)
        return fresh

    monkeypatch.setattr(waiting.provider, "get", late)
    waiting.worker.execute(job)
    receipt = waiting.child.get("exchange:2:receipt")
    assert waiting.child.bytes("exchange:2:receipt", receipt["raw_response_blob"]) == fresh.body
    assert saved(queue, job)["status"] == "running"
    queue.schedule(set())
    assert saved(queue, job)["status"] == "interrupted"
    assert waiting.child.head()["submissions"] == 1


def test_revoked_receipt_after_claim_stops_the_timer_before_http(waiting, producer):
    job = waiting.claim()
    child = waiting.child
    receipt = child.get("exchange:1:receipt")
    anchor = child.repo.create(
        child.project,
        "Policy",
        dict(policy_kind="data", rules=dict(fixture=True)),
        producer=producer,
        operation_id=uuid4(),
    )
    event = DependencyLedger(child.repo).invalidate(
        child.project, anchor.ref, reason="Withdrawal after scheduler claim", category="quality"
    )
    with child.repo.database.transaction() as tx:
        query(
            tx,
            "INSERT INTO blob_access_revocations VALUES(:p,:sha,:event,'Receipt denial')",
            p=child.project,
            sha=receipt["raw_response_blob"]["sha256"],
            event=event,
        )
    waiting.worker.execute(job)
    assert [kind for kind, _ in waiting.provider.calls] == ["submit"]
    assert saved(waiting.worker.queue, job)["error_code"] == "reference_unavailable"
    assert waiting.parent.read()["status"] == "needs_attention"


def test_completed_observation_hands_original_command_back_to_production(waiting, monkeypatch):
    queue = waiting.worker.queue
    waiting.provider.responses = iter([response("completed", steps=[])])
    current = waiting.claim()
    with monkeypatch.context() as probe:
        probe.setattr(providers, "credentials", lambda *args: pytest.fail("poll entered production"))
        waiting.worker.execute(current)
    row = saved(queue, current)
    assert row["status"] == "queued" and row["research_ready"], row["error_code"]
    assert waiting.child.get("exchange:2:receipt")
    assert queue.claim(CONTROL) is None
    new_worker = Worker(local_queue(waiting.store))
    resumed = new_worker.queue.claim(COMMANDS)
    assert resumed["command_id"] == current["command_id"] and "poll" not in resumed
    assert resumed["resume_revision"] == current["resume_revision"]
    assert resumed["claim_token"] != current["claim_token"]
    assert [kind for kind, _ in waiting.provider.calls] == ["submit", "get"]
