"""Hosted jobs retain an initiating grant, never an HTTP session or an owner bypass."""

from threading import Event
from uuid import uuid4

import pytest

from podgen.domain.canonical import digest
from podgen.domain.errors import AccessDenied, Conflict
from podgen.persistence.database import one
from podgen.web.auditions.preview_preparation import VERSION
from podgen.web.auditions.store import Auditions, confirmation
from podgen.web.config import Preset, WorkspaceSettings
from podgen.web.identity import memberships, sessions
from podgen.web.identity.memberships import MemberChange
from podgen.web.jobs import AUDITIONS, JobStopped
from tests.episode_production_support import setup_episode
from tests.support.delivery import DeliveryDriver
from tests.support.web_worker import expire, running, saved

from .generation_support import policy, verified
from .queue_support import isolate_queue
from .support import sign_in, workspace


@pytest.fixture
def team(database, repo, producer, monkeypatch):
    owner = workspace(database, repo.objects, sign_in(database))
    secret = sign_in(database)
    account = workspace(database, repo.objects, secret).initiator_id
    memberships.change(owner, account, MemberChange(role="editor", expected_revision=0))
    editor = workspace(database, repo.objects, secret, owner.project)
    config, *_ = setup_episode(owner.repo, (owner.project, None), producer, monkeypatch, enable_browser=False)
    q = DeliveryDriver(database, repo.objects, paid=True, previews=True)
    with isolate_queue(database):
        yield (
            owner,
            editor,
            secret,
            q,
            verified(config, monkeypatch).model_copy(update=dict(target_seconds=840)),
        )


def revoke(owner, editor):
    memberships.change(
        owner, editor.initiator_id, MemberChange(role=None, expected_revision=editor.grant_revision)
    )


def prepare_preview(store, config):
    identity = uuid4()
    production = config.model_copy(update={"run_id": identity})
    metadata = dict(version=VERSION, production=production.model_dump(mode="json"), max_cost_usd="1")
    metadata["manifest_hash"] = digest(metadata)
    request = dict(preset_id="test", preset_hash=Preset("test", "Science", production).fingerprint)
    return Auditions(store).insert(identity, metadata["manifest_hash"], "s", request, metadata)


def admit_preview(store, preview):
    from podgen.episodes.production.contracts import ProductionConfig

    config = ProductionConfig.model_validate(preview["prepared"]["production"])
    offers = WorkspaceSettings({"test": Preset("test", "Science", config)}, True, True, policy())
    auditions = Auditions(store, offers=offers)
    approval, identity = confirmation(preview), preview["audition_id"]
    job = auditions.enqueue(identity, approval, True)
    replay = auditions.enqueue(identity, approval, False)
    assert replay == job
    return job


def test_preview_replay_cancel_and_fresh_confirmation(team):
    owner, editor, _, q, config = team
    initial = prepare_preview(editor, config)
    job = admit_preview(editor, initial)
    assert job["prepared_by"] == job["initiator_id"] == editor.initiator_id
    assert job["grant_revision"] == editor.grant_revision
    audition = Auditions(owner)
    cancelled = audition.cancel(job["audition_id"], expected_confirmation=confirmation(initial))
    assert cancelled["status"] == "cancelled"
    with pytest.raises(Conflict, match="confirmation_changed"):
        audition.enqueue(job["audition_id"], confirmation(initial), True)
    next_job = admit_preview(owner, cancelled)
    assert confirmation(next_job) != confirmation(job)
    assert next_job["initiator_id"] == owner.initiator_id


def test_preview_grant_is_not_restored_by_reinviting_editor(team):
    owner, editor, _, q, config = team
    job = admit_preview(editor, prepare_preview(editor, config))
    revoke(owner, editor)
    memberships.change(owner, editor.initiator_id, MemberChange(role="editor", expected_revision=2))
    assert q.claim(AUDITIONS) is None
    denied = saved(q, job)
    assert denied["status"] == "interrupted" and denied["error_code"] == "job_grant_revoked"
    assert confirmation(denied) != confirmation(job)


def test_preview_logout_keeps_consent_but_revocation_blocks_dispatch_and_completion(team):
    owner, editor, secret, q, config = team
    queued = admit_preview(editor, prepare_preview(editor, config))
    sessions.logout(q.database, secret)
    active = q.claim(AUDITIONS)
    assert active["audition_id"] == queued["audition_id"]
    q.dispatch(None, active, "model_submit", "request")
    revoke(owner, editor)
    assert saved(q, active)["status"] == "interrupted"
    with pytest.raises(JobStopped, match="delivery_lost"):
        q.dispatch(None, active, "model_submit", "request")
    with pytest.raises(JobStopped, match="delivery_lost"):
        q.finish(active, "completed", result=dict(master="late"))
    after = saved(q, active)
    assert after["status"] == "interrupted" and after["result"] is None
    with q.database.read_transaction() as tx:
        assert not one(
            tx,
            "SELECT 1 FROM execution_entries WHERE project_id=:p AND checkpoint_kind LIKE '%submit_intent'",
            p=owner.project,
        )
    assert confirmation(admit_preview(owner, after)) != confirmation(active)


def test_post_dispatch_revocation_retains_receipt_for_owner_without_second_submission(team, monkeypatch):

    from podgen.episodes.production import providers
    from podgen.episodes.production.journal import ProductionJournal
    from podgen.episodes.production.topic import initial_research_id
    from podgen.research.hosted.journal import ResearchJournal
    from podgen.web import commands, episodes
    from podgen.web.contracts import CommandInput, EpisodeInput
    from podgen.web.worker import Worker
    from tests.hosted_research_support import Provider, response

    owner, editor, _, q, config = team
    parent = ProductionJournal(owner.repo, owner.project, config.run_id)
    preset = Preset("test", "Science", config)
    settings = WorkspaceSettings({preset.id: preset}, True, True, policy())
    show = editor.save_show(
        dict(
            name="History", audience="A general audience", preset_id=preset.id, preset_hash=preset.fingerprint
        )
    )
    episodes.create(
        editor,
        settings,
        EpisodeInput(
            run_id=config.run_id,
            show_id=show["id"],
            show_revision=1,
            topic="How did this happen?",
            minutes=14,
            knowledge_cutoff="2026-12-01",
        ),
    )
    config = type(config).model_validate(parent.read()["configuration"])
    child = ResearchJournal(owner.repo, owner.project, initial_research_id(config))

    def admit(store, action):
        body = CommandInput(command_id=uuid4(), operation=action, expected_revision=parent.read()["revision"])
        episodes.submit_command(
            store,
            settings,
            config.run_id,
            body,
        )

    class Withdraw(Provider):
        def submit(self, *args):
            revoke(owner, editor)
            return super().submit(*args)

    provider = Withdraw(response(), response())
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture")
    monkeypatch.setattr(providers, "research_provider", lambda _: provider)
    worker = Worker(q)
    admit(editor, "run")
    initial = q.claim()
    worker.execute(initial)
    # This test drives a single delivery manually. In production Procrastinate
    # releases the queue lock when the interrupted task returns.
    from tests.support.delivery import acknowledge

    with q.database.transaction() as tx:
        acknowledge(tx, initial["worker_id"], initial["delivery_id"])
    interrupted = saved(q, initial)
    assert interrupted["status"] == "interrupted" and interrupted["error_code"] == "job_grant_revoked"
    assert child.get("exchange:1:receipt") and not child.get("exchange:2:intent")
    assert (
        commands.pause(owner, config.run_id, expected_command_id=initial["command_id"])["status"] == "paused"
    )
    admit(owner, "resume")
    resumed = q.claim()
    assert resumed["initiator_id"] == owner.initiator_id
    worker.execute(resumed)
    assert saved(q, resumed)["status"] == "queued"
    assert child.get("exchange:2:receipt")
    assert [action for action, _ in provider.calls] == ["submit", "get"]
    commands.pause(owner, config.run_id, expected_command_id=resumed["command_id"])
    assert saved(q, resumed)["status"] == "cancelled"


@pytest.fixture
def contenders(team, producer, monkeypatch):
    owner, _, _, q, config = team
    other = workspace(q.database, q.objects, sign_in(q.database))
    second_config, *_ = setup_episode(
        other.repo, (other.project, None), producer, monkeypatch, enable_browser=False
    )
    return q, owner, config, other, second_config


def test_equal_priority_deliveries_follow_submission_order(contenders):
    q, owner, config, other, second_config = contenders
    first = admit_preview(owner, prepare_preview(owner, config))
    second = admit_preview(owner, prepare_preview(owner, config))
    contender = admit_preview(other, prepare_preview(other, second_config))
    job = q.claim(AUDITIONS)
    assert job["audition_id"] == first["audition_id"]
    q.finish(job, "failed", "fixture")
    job = q.claim(AUDITIONS)
    assert job["audition_id"] == second["audition_id"]
    assert q.claim(AUDITIONS)["audition_id"] == contender["audition_id"]
    assert q.claim(AUDITIONS) is None


def test_admitted_work_does_not_read_or_lock_browser_memberships(contenders):
    from podgen.web.worker import Worker

    q, owner, config, other, second = contenders
    first = admit_preview(owner, prepare_preview(owner, config))
    next_job = admit_preview(other, prepare_preview(other, second))
    started = {owner.project: Event(), other.project: Event()}
    calls = []

    def execute(store, job, **kwargs):
        calls.append(job["audition_id"])
        started[store.project].set()
        return {"master": {"record_id": "fixture"}}

    with q.database.engine.connect() as tx:
        one(tx, "SELECT 1 FROM web_memberships WHERE project_id=:p FOR UPDATE", p=owner.project)
        with running(Worker(q, command_slots=0, audition_executor=execute)):
            try:
                assert started[other.project].wait(3)
                assert started[owner.project].wait(3)
            finally:
                tx.rollback()
    assert sorted(calls) == sorted([next_job["audition_id"], first["audition_id"]])


def test_expired_job_recovery_does_not_enter_another_projects_work(contenders):
    q, owner, config, other, second = contenders
    first = admit_preview(owner, prepare_preview(owner, config))
    pending = admit_preview(other, prepare_preview(other, second))
    expire(q, q.claim(AUDITIONS))
    q.recover()
    assert saved(q, first)["status"] == "interrupted"
    assert q.claim(AUDITIONS)["audition_id"] == pending["audition_id"]


def test_spending_pause_skips_new_jobs_and_their_wakeups_but_keeps_polls(team):
    from podgen.persistence.database import query
    from podgen.web.jobs import COMMANDS, CONTROL, lanes

    owner, _, _, q, config = team
    preview = admit_preview(owner, prepare_preview(owner, config))
    command = uuid4()
    with q.database.engine.connect() as tx:
        worker = one(tx, "SELECT procrastinate_register_worker_v1() AS id")["id"]
        # This transaction rolls back all changes to global policy and the
        # synthetic polling row. Other tests retain their configured switch.
        query(tx, "UPDATE web_spend_control SET enabled=false WHERE singleton")
        query(
            tx,
            """INSERT INTO web_commands(project_id,command_id,actor_id,run_id,operation,payload,fingerprint,
                initiator_id,grant_revision,available_at)
                VALUES (:p,:id,:actor,:run,'run','{}','fixture',:owner,:revision,now())""",
            p=owner.project,
            id=command,
            actor=owner.repo.actor_id,
            run=config.run_id,
            owner=owner.initiator_id,
            revision=owner.grant_revision,
        )
        for lane in (AUDITIONS, COMMANDS):
            with pytest.raises(lanes.Paused), tx.begin_nested():
                row = one(
                    tx,
                    "SELECT id FROM procrastinate_fetch_job_v2(CAST(:names AS varchar[]), :worker)",
                    worker=worker,
                    names=lanes.queues(None, lane, True),
                )
                lanes.activate(tx, lane, None, row["id"], worker)
        query(
            tx,
            "UPDATE web_commands SET resume_revision=3,available_at=now()-interval '1 second' WHERE command_id=:id",
            id=command,
        )
        row = one(
            tx,
            "SELECT id FROM procrastinate_fetch_job_v2(CAST(:names AS varchar[]), :worker)",
            worker=worker,
            names=lanes.queues(None, CONTROL, True),
        )
        assert lanes.activate(tx, CONTROL, None, row["id"], worker)["command_id"] == command
    assert q.claim(AUDITIONS)["audition_id"] == preview["audition_id"]


def test_lost_delivery_rolls_back_request_and_intent(team):
    from podgen.domain.dispatch import bind, publishing
    from podgen.runtime.recording.attempts import prefix
    from podgen.runtime.recording.journal import AudioJournal
    from podgen.web.jobs import DeliveryLost

    owner, _, _, q, config = team
    admit_preview(owner, prepare_preview(owner, config))
    claimed = q.claim(AUDITIONS)
    journal = AudioJournal(owner.repo, owner.project, uuid4())
    key = prefix("sample", 1) + ":submit"
    action = f"{journal.run_id}:sample:1"

    def commit(tx, kind, identity):
        q.dispatch(tx, claimed, kind, identity)

    expire(q, claimed)
    with bind(lambda *_: None, commit=commit), pytest.raises(DeliveryLost):
        with publishing("audio_submit", action):
            journal.put(key, {"contract": "audio-submit-intent/1"})
    assert journal.get(key) is None
    with q.database.read_transaction() as tx:
        assert not one(
            tx,
            "SELECT 1 FROM execution_entries WHERE project_id=:p AND checkpoint_kind LIKE '%submit_intent'",
            p=owner.project,
        )


def test_revocation_interrupts_the_job_before_submission(team):
    from functools import partial
    from types import SimpleNamespace

    from podgen.domain.dispatch import bind
    from podgen.runtime.editorial.invocation.gateway import ModelGateway
    from podgen.web.jobs.dispatch import checkpoint
    from tests.support.model_step_publication import run, setup

    owner, editor, _, q, config = team
    admit_preview(editor, prepare_preview(editor, config))
    job = q.claim(AUDITIONS)
    _, root, journal, turn, phase, snapshot, manifest, profile, limits, _ = setup(
        q.repository(job), (owner.project, None)
    )

    revoke(owner, editor)
    provider = SimpleNamespace(submit=lambda *a, **kw: pytest.fail("revoked submit"))
    with (
        bind(
            lambda kind, identity: q.dispatch(None, job, kind, identity),
            hosted=True,
            checkpoint=partial(checkpoint, job),
        ),
        pytest.raises(JobStopped, match="delivery_lost"),
    ):
        run(
            ModelGateway(journal, lambda _: provider),
            turn,
            profile,
            limits,
            prepared_phase=phase,
            request_snapshot=snapshot,
            manifest_snapshot=manifest,
        )
    with q.database.read_transaction() as tx:
        assert not one(
            tx,
            "SELECT 1 FROM execution_entries WHERE project_id=:p AND checkpoint_kind LIKE '%submit_intent'",
            p=owner.project,
        )
        assert not one(
            tx,
            """SELECT 1 FROM execution_entries WHERE project_id=:p
            AND run_id=:r AND checkpoint_kind LIKE '%submit_intent'""",
            p=owner.project,
            r=root["run_id"],
        )


def test_claimed_worker_cannot_change_workspace_or_assume_operator_role(contenders):
    queue, owner, config, other, _ = contenders
    admit_preview(owner, prepare_preview(owner, config))
    job = queue.claim(AUDITIONS)
    worker = queue.repository(job)
    with queue.database.read_transaction() as tx:
        for reader in (worker, worker.for_purpose("generation")):
            reader.authorize_project(tx, owner.project, write=True)
            with pytest.raises(AccessDenied):
                reader.authorize_project(tx, other.project)
            with pytest.raises(AccessDenied):
                reader.authorize_project(tx, owner.project, operator=True)
    from podgen.runtime.editorial.journal import WritingJournal

    with pytest.raises(AccessDenied):
        WritingJournal(worker, other.project).record(dict(text="wrong workspace"))
    with pytest.raises(AccessDenied):
        WritingJournal(worker, other.project).run(uuid4())
    queue.finish(job, "failed", "fixture")
