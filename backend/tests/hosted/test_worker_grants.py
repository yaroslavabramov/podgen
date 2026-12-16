"""Hosted jobs retain an initiating grant, never an HTTP session or an owner bypass."""

from threading import Event
from uuid import uuid4

import pytest

from podgen.domain.canonical import digest
from podgen.domain.errors import Conflict
from podgen.persistence.database import one
from podgen.web.auditions.preview_preparation import VERSION
from podgen.web.auditions.store import Auditions, confirmation
from podgen.web.config import Preset, WorkspaceSettings
from podgen.web.funding import Funding
from podgen.web.identity import memberships, sessions
from podgen.web.identity.memberships import MemberChange
from podgen.web.jobs import AUDITIONS, JobStopped, Queue
from tests.episode_production_support import setup_episode
from tests.support.web_worker import expire, running, saved

from .funding_support import credit, policy, verified
from .queue_support import isolate_queue
from .support import sign_in, workspace


@pytest.fixture
def team(database, repo, producer, monkeypatch):
    funding = Funding(policy())
    owner = workspace(database, repo.objects, sign_in(database), funding=funding)
    secret = sign_in(database)
    account = workspace(database, repo.objects, secret).initiator_id
    memberships.change(owner, account, MemberChange(role="editor", can_spend=True, expected_revision=0))
    editor = workspace(database, repo.objects, secret, owner.project, funding=funding)
    credit(database, owner.project, 100)
    config, *_ = setup_episode(owner.repo, (owner.project, None), producer, monkeypatch, enable_browser=False)
    q = Queue(database, repo.objects, funding=funding, paid=True, previews=True)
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
    offers = WorkspaceSettings({"test": Preset("test", "Science", config)}, True, True)
    auditions = Auditions(store, offers=offers)
    approval, identity = confirmation(preview), preview["audition_id"]
    quote = auditions.quote(identity, approval)
    job = auditions.enqueue(
        identity, approval, True, quote_hash=quote["quote_hash"], available=lambda tx: True
    )
    replay = auditions.enqueue(
        identity, approval, False, quote_hash=quote["quote_hash"], available=lambda tx: False
    )
    assert replay == job
    return job


def test_preview_quote_replay_cancel_and_fresh_confirmation(team):
    owner, editor, _, q, config = team
    initial = prepare_preview(editor, config)
    job = admit_preview(editor, initial)
    assert job["prepared_by"] == job["initiator_id"] == editor.initiator_id
    assert job["grant_revision"] == editor.grant_revision and job["admission_id"]
    with q.database.read_transaction() as tx:
        assert owner.funding.balance(tx, owner.project)["held_credits"] == 3
    revoke(owner, editor)
    audition = Auditions(owner)
    cancelled = audition.cancel(job["audition_id"], expected_confirmation=confirmation(initial))
    assert cancelled["status"] == "cancelled"
    with q.database.read_transaction() as tx:
        assert owner.funding.balance(tx, owner.project)["held_credits"] == 0
    with pytest.raises(Conflict, match="quote_changed"):
        audition.quote(job["audition_id"], confirmation(initial))
    next_job = admit_preview(owner, cancelled)
    assert next_job["admission_id"] != job["admission_id"]
    assert next_job["initiator_id"] == owner.initiator_id


def test_preview_grant_is_not_restored_by_reinviting_editor(team):
    owner, editor, _, q, config = team
    job = admit_preview(editor, prepare_preview(editor, config))
    revoke(owner, editor)
    memberships.change(
        owner, editor.initiator_id, MemberChange(role="editor", can_spend=True, expected_revision=2)
    )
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
    q.dispatch(None, active, "model_count", "request")
    revoke(owner, editor)
    with pytest.raises(JobStopped, match="grant_revoked"):
        q.dispatch(None, active, "model_submit", "request")
    q.finish(active, "completed", result=dict(master="late"))
    after = saved(q, active)
    assert after["status"] == "interrupted" and after["result"] is None
    with q.database.read_transaction() as tx:
        assert not one(tx, "SELECT 1 FROM web_provider_dispatches WHERE project_id=:p", p=owner.project)
    assert admit_preview(owner, after)["admission_id"] != active["admission_id"]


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
    settings = WorkspaceSettings({preset.id: preset}, True, True)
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
        quote = episodes.quote_command(store, settings, config.run_id, body)
        episodes.submit_command(
            store,
            settings,
            config.run_id,
            body,
            quote_hash=quote["quote_hash"],
            available=lambda *a, **kw: True,
        )
        return quote

    class Withdraw(Provider):
        def submit(self, *args):
            revoke(owner, editor)
            return super().submit(*args)

    provider = Withdraw(response(), response())
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture")
    monkeypatch.setattr(providers, "research_provider", lambda _: provider)
    worker = Worker(q)
    assert admit(editor, "run")["additional_hold_credits"] == 28
    initial = q.claim()
    worker.execute(initial)
    interrupted = saved(q, initial)
    assert interrupted["status"] == "interrupted" and interrupted["error_code"] == "job_grant_revoked"
    assert child.get("exchange:1:receipt") and not child.get("exchange:2:intent")
    assert (
        commands.pause(owner, config.run_id, expected_command_id=initial["command_id"])["status"] == "paused"
    )
    assert admit(owner, "resume")["additional_hold_credits"] == 0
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
    other = workspace(q.database, q.objects, sign_in(q.database), funding=q.funding)
    credit(q.database, other.project, 100)
    second_config, *_ = setup_episode(
        other.repo, (other.project, None), producer, monkeypatch, enable_browser=False
    )
    return q, owner, config, other, second_config


def test_recently_served_workspace_waits_behind_other_ready_projects(contenders):
    q, owner, config, other, second_config = contenders
    first = admit_preview(owner, prepare_preview(owner, config))
    second = admit_preview(owner, prepare_preview(owner, config))
    contender = admit_preview(other, prepare_preview(other, second_config))
    job = q.claim(AUDITIONS)
    assert job["audition_id"] == first["audition_id"]
    q.finish(job, "failed", "fixture")
    assert q.claim(AUDITIONS)["audition_id"] == contender["audition_id"]
    assert q.claim(AUDITIONS)["audition_id"] == second["audition_id"]
    assert q.claim(AUDITIONS) is None


def test_busy_grant_yields_to_other_workspaces_without_rejecting_the_job(contenders):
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
                assert not started[owner.project].is_set()
                assert saved(q, first)["status"] == "queued"
            finally:
                tx.rollback()
            assert started[owner.project].wait(3)
    assert calls == [next_job["audition_id"], first["audition_id"]]


def test_blocked_settlement_frees_the_worker_for_another_workspace(contenders):
    from podgen.persistence.database import Database
    from podgen.web.worker import Worker

    queue, owner, config, other, second = contenders
    first = admit_preview(owner, prepare_preview(owner, config))
    next_job = admit_preview(other, prepare_preview(other, second))
    started, finish, advanced = Event(), Event(), Event()
    calls = []

    def execute(run, job, **kwargs):
        calls.append(job)
        if run.project == owner.project:
            started.set()
            assert finish.wait(8)
        else:
            advanced.set()
        return {"master": {"record_id": "fixture"}}

    service = Database.for_service(queue.database.engine.url, "worker", connections=6)
    q = Queue(service, queue.objects, funding=queue.funding, previews=True)
    try:
        with running(Worker(q, command_slots=0, audition_executor=execute)):
            try:
                assert started.wait(4)
                with queue.database.transaction() as tx:
                    one(
                        tx,
                        "SELECT 1 FROM web_credit_accounts WHERE project_id=:p FOR UPDATE",
                        p=owner.project,
                    )
                    finish.set()
                    assert advanced.wait(5)
                    assert saved(q, first)["status"] == "running"
            finally:
                finish.set()
        assert [job["audition_id"] for job in calls] == [first["audition_id"], next_job["audition_id"]]
        assert saved(q, next_job)["status"] == "completed"
        expire(q, calls[0])
        q.next_delay({AUDITIONS})
        assert saved(q, first)["status"] == "interrupted" and q.claim(AUDITIONS) is None
    finally:
        service.engine.dispose()


def test_busy_wallet_leaves_only_its_own_expired_job_for_the_next_pass(contenders):
    q, owner, config, other, second = contenders
    admit_preview(owner, prepare_preview(owner, config))
    admit_preview(other, prepare_preview(other, second))
    jobs = sorted([q.claim(AUDITIONS), q.claim(AUDITIONS)], key=lambda job: job["project_id"])
    for job in jobs:
        expire(q, job)
    blocked, free = jobs
    with q.database.transaction() as tx:
        one(tx, "SELECT 1 FROM web_credit_accounts WHERE project_id=:p FOR UPDATE", p=blocked["project_id"])
        q.next_delay({AUDITIONS})
        assert saved(q, blocked)["status"] == "running"
        assert saved(q, free)["status"] == "interrupted"
    q.next_delay({AUDITIONS})
    assert saved(q, blocked)["status"] == "interrupted"


def test_spending_pause_skips_new_jobs_and_their_wakeups_but_keeps_polls(team):
    from podgen.persistence.database import query
    from podgen.web.jobs import COMMANDS, scheduling

    owner, _, _, q, config = team
    preview = admit_preview(owner, prepare_preview(owner, config))
    command = uuid4()
    with q.database.engine.connect() as tx:
        # This transaction rolls back all changes to global policy and the
        # synthetic polling row. Other tests retain their configured switch.
        query(tx, "UPDATE web_spend_control SET enabled=false WHERE singleton")
        query(
            tx,
            """INSERT INTO web_commands(project_id,command_id,actor_id,run_id,operation,payload,fingerprint,
                initiator_id,grant_revision)
                VALUES (:p,:id,:actor,:run,'run','{}','fixture',:owner,:revision)""",
            p=owner.project,
            id=command,
            actor=owner.repo.actor_id,
            run=config.run_id,
            owner=owner.initiator_id,
            revision=owner.grant_revision,
        )
        assert scheduling.claim(tx, AUDITIONS, None, True, 120) is None
        assert scheduling.claim(tx, COMMANDS, None, True, 120) is None
        delay, expired = scheduling.wakeup(tx, None, [(AUDITIONS, True, True)])
        expiry_only, same_expiry = scheduling.wakeup(tx, None, [(AUDITIONS, True, False)])
        assert expired == same_expiry
        assert delay == (None if expiry_only is None else pytest.approx(expiry_only, abs=0.2))
        query(tx, "UPDATE web_commands SET resume_revision=3 WHERE command_id=:id", id=command)
        assert scheduling.claim(tx, COMMANDS, None, True, 120)["command_id"] == command
    assert q.claim(AUDITIONS)["audition_id"] == preview["audition_id"]


def test_lease_expiry_while_reserving_rolls_back_charge_and_intent(team, monkeypatch):
    from podgen.domain.dispatch import bind, publishing
    from podgen.persistence.database import query
    from podgen.runtime.evaluation.audio.attempts import prefix
    from podgen.runtime.evaluation.audio.journal import AudioJournal
    from podgen.web.jobs import LeaseLost

    owner, _, _, q, config = team
    admit_preview(owner, prepare_preview(owner, config))
    claimed = q.claim(AUDITIONS)
    journal = AudioJournal(owner.repo, owner.project, uuid4())
    key = prefix("sample", 1) + ":submit"
    action = f"{journal.run_id}:sample:1"
    verify = q.funding.verify
    reserved = []

    def blocked(tx, job, **args):
        verify(tx, job, **args)
        reserved.append(True)
        query(tx, "SELECT pg_sleep(0.6)")

    def commit(tx, kind, identity):
        q.dispatch(tx, claimed, kind, identity)

    monkeypatch.setattr(q.funding, "verify", blocked)
    with q.database.transaction() as tx:
        query(
            tx,
            """UPDATE web_auditions SET lease_until=clock_timestamp()+interval '0.4 seconds'
             WHERE claim_token=:token""",
            token=claimed["claim_token"],
        )
    with bind(lambda *_: None, commit=commit), pytest.raises(LeaseLost):
        with publishing("audio_submit", action):
            journal.put(key, {"contract": "audio-submit-intent/1"})
    assert reserved and journal.get(key) is None
    with q.database.read_transaction() as tx:
        assert not one(tx, "SELECT 1 FROM web_provider_dispatches WHERE project_id=:p", p=owner.project)
