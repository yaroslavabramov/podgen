"""Real PostgreSQL atomicity and complete-operation work bounds (no provider API)."""

import io
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
from threading import Event
from uuid import uuid4

import pytest
from sqlalchemy import event

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied, Conflict
from podgen.persistence.database import one, query
from podgen.persistence.dependencies import DependencyLedger
from podgen.persistence.repository import Repository
from podgen.research.export import export
from podgen.research.hosted.contracts import Approval, GeminiProfile, ResearchConfig
from podgen.research.hosted.journal import ResearchJournal
from podgen.research.hosted.projection import intent_head
from podgen.research.hosted.service import advance, approve, prepare
from podgen.research.hosted.state import status
from podgen.research.hosted.transport import Response
from tests.hosted_research_support import Provider, response


@pytest.fixture
def research(repo, scope, monkeypatch):
    project, _ = scope
    production = Repository(repo.database, repo.objects, repo.actor_id)
    journal = ResearchJournal(production, project, uuid4())
    monkeypatch.setenv("HEAD_FIXTURE_KEY", "fixture")
    config = ResearchConfig(
        run_id=journal.run_id,
        assignment=dict(
            user_request="Clock history", output_language="en", scope=dict(source_mode="open_web")
        ),
        instructions="Research the assignment.",
        profile=GeminiProfile(agent="deep-research-preview-04-2026", credential_env="HEAD_FIXTURE_KEY"),
    )
    manifest = prepare(journal, config)
    approve(
        journal,
        Approval(
            request_hash=manifest["request_hash"],
            reason="Fake-provider fixture",
            accepts_variable_provider_cost=True,
        ),
    )
    return journal


def reopen(journal):
    return ResearchJournal(journal.repo, journal.project, journal.run_id)


def test_complete_next_poll_work_is_constant_after_1_20_100_polls(research, monkeypatch, record_property):
    journal = research
    provider = Provider(*(response(steps=[dict(content="historical body " * 100)]) for _ in range(105)))
    work = Counter()
    measurements = []

    def sql(conn, cursor, statement, parameters, context, many):
        work["sql_calls"] += 1
        work["sql_rows"] += max(0, cursor.rowcount)

    original_read = journal.repo.objects.read
    original_publish = journal.repo.objects.publish

    def read(project, ref):
        value = original_read(project, ref)
        work["object_reads"] += 1
        work["object_bytes_read"] += len(value)
        return value

    def publish(project, staged):
        value = original_publish(project, staged)
        work["object_writes"] += 1
        work["object_bytes_written"] += value.byte_length
        return value

    monkeypatch.setattr(journal.repo.objects, "read", read)
    monkeypatch.setattr(journal.repo.objects, "publish", publish)
    advance(journal, provider)
    event.listen(journal.repo.database.engine, "after_cursor_execute", sql)
    try:
        for number in range(1, 101):
            if number in (1, 20, 100):
                work.clear()
                assert advance(reopen(journal), provider)["state"] == "in_progress"
                poll = dict(work)
                work.clear()
                assert status(reopen(journal))["state"] == "in_progress"
                measurements.append(dict(polls=number, poll=poll, status=dict(work)))
            else:
                advance(journal, provider)
    finally:
        event.remove(journal.repo.database.engine, "after_cursor_execute", sql)
    record_property("hosted_research_work", measurements)
    assert measurements[0]["poll"] == measurements[1]["poll"] == measurements[2]["poll"]
    assert measurements[0]["status"] == measurements[1]["status"] == measurements[2]["status"]
    assert measurements[0]["poll"]["object_reads"] == 1
    assert measurements[0]["status"].get("object_reads", 0) == 0
    assert sum(kind == "submit" for kind, _ in provider.calls) == 1


@pytest.mark.parametrize("stage", ["intent", "receipt"])
def test_failed_head_update_rolls_back_corresponding_record(research, monkeypatch, stage):
    from podgen.research.hosted import journal as module

    journal = research
    original = module.one

    def fail(tx, statement, **params):
        if "UPDATE hosted_research_heads" in statement and params["next"] == (1 if stage == "intent" else 2):
            raise RuntimeError("interruption inside exchange transaction")
        return original(tx, statement, **params)

    monkeypatch.setattr(module, "one", fail)
    reply = response(marker=str(uuid4()))
    provider = Provider(reply, response())
    with pytest.raises(RuntimeError):
        advance(journal, provider)
    monkeypatch.setattr(module, "one", original)
    with journal.repo.database.read_transaction() as tx:
        assert (
            one(
                tx,
                "SELECT 1 FROM blobs WHERE project_id=:p AND sha256=:h",
                p=journal.project,
                h=sha256(reply.body).hexdigest(),
            )
            is None
        )
    reopened = reopen(journal)
    assert reopened.get(f"exchange:1:{stage}") is None
    assert reopened.get("job") is None
    assert reopened.head()["revision"] == (0 if stage == "intent" else 1)
    assert advance(reopened, provider)["state"] == ("in_progress" if stage == "intent" else "outcome_unknown")
    assert sum(kind == "submit" for kind, _ in provider.calls) == 1


def test_receipt_commit_survives_crash_before_result_and_reopen(research, monkeypatch):
    journal = research
    original = journal.exchange

    def fail(key, *args):
        result = original(key, *args)
        if key.endswith(":receipt"):
            raise RuntimeError("crash after committed receipt")
        return result

    monkeypatch.setattr(journal, "exchange", fail)
    provider = Provider(
        response(
            "completed", steps=[dict(type="model_output", content=[dict(type="text", text="Full report")])]
        )
    )
    with pytest.raises(RuntimeError):
        advance(journal, provider)
    reopened = reopen(journal)
    assert reopened.head()["last_exchange"]["receipt"] is True
    assert reopened.head()["job_recorded"] is True and reopened.get("job")["provider_job_id"] == "job/one"
    assert advance(reopened, provider)["state"] == "completed"
    assert len(provider.calls) == 1


@pytest.mark.parametrize("purpose", ["generation", "evaluation"])
def test_empty_poll_captures_receipt_when_empty_blob_is_private(research, repo, tmp_path, purpose):
    project = research.project
    empty = repo.save_blob(project, io.BytesIO(b""), "text/plain")
    private = RuntimeRef(record_kind="tool_execution", record_id=uuid4())
    repo.append_runtime(project, private, dict(body=empty.model_dump(mode="json")), audience="evaluator")
    with repo.database.read_transaction() as tx:
        assert one(
            tx,
            "SELECT 1 FROM protected_byte_hashes WHERE project_id=:p AND sha256=:sha",
            p=project,
            sha=empty.sha256,
        )
    journal = research if purpose == "generation" else ResearchJournal(repo, project, research.run_id)
    provider = Provider(
        response(),
        Response(None, {}, b"", False, "ReadTimeout"),
        response(
            "completed", steps=[dict(type="model_output", content=[dict(type="text", text="Full report")])]
        ),
    )
    assert advance(journal, provider)["state"] == "in_progress"
    failed = advance(reopen(journal), provider)
    assert (failed["state"], failed["operation_error"]) == ("in_progress", "ReadTimeout")
    archived = reopen(journal)
    assert archived.head()["last_exchange"]["receipt"] is True
    receipt = archived.get("exchange:2:receipt")
    assert receipt["contract"] == "hosted-research-http/2"
    assert receipt["raw_response_blob"] is None
    assert (receipt["status_code"], receipt["complete"], receipt["error"]) == (None, False, "ReadTimeout")
    assert advance(archived, provider)["state"] == "completed"
    assert advance(reopen(journal), provider)["state"] == "completed"
    assert [kind for kind, _ in provider.calls] == ["submit", "get", "get"]
    assert provider.calls[1][1][1] == provider.calls[2][1][1] == "job/one"
    exported = tmp_path / "export"
    assert export(archived, exported)["state"] == "completed"
    assert (exported / "exchange-2" / "response.bin").read_bytes() == b""


def test_stale_head_writer_cannot_append_an_exchange(research):
    journal = research
    before = journal.head()
    first = intent_head(before, "submit")
    journal.exchange("exchange:1:intent", dict(operation="submit"), before, first)
    with pytest.raises(Conflict, match="head_changed"):
        journal.exchange("orphan:intent", dict(operation="submit"), before, first)
    assert journal.get("orphan:intent") is None
    assert journal.head() == first


def test_concurrent_advance_cannot_send_a_second_submission(research):
    entered, release = Event(), Event()

    class BlockingProvider(Provider):
        def submit(self, *args):
            entered.set()
            assert release.wait(10)
            return super().submit(*args)

    provider = BlockingProvider(response())
    with ThreadPoolExecutor(max_workers=1) as pool:
        running = pool.submit(advance, research, provider)
        try:
            assert entered.wait(10)
            with pytest.raises(Conflict, match="run_busy"):
                advance(reopen(research), provider)
        finally:
            release.set()
        assert running.result(timeout=10)["state"] == "in_progress"
    assert len(provider.calls) == 1 and research.head()["submissions"] == 1


def test_legacy_archive_is_adopted_once_and_unchanged(research, monkeypatch):
    journal = research
    provider = Provider(*(response() for _ in range(21)))
    for _ in range(20):
        advance(journal, provider)
    with journal.repo.database.transaction() as tx:
        count = one(tx, "SELECT count(*) AS n FROM runtime_records WHERE project_id=:p", p=journal.project)[
            "n"
        ]
        query(
            tx,
            "DELETE FROM hosted_research_heads WHERE project_id=:p AND run_id=:r",
            p=journal.project,
            r=journal.run_id,
        )
    reopened = reopen(journal)
    assert status(reopened)["provider_job_id"] == "job/one"
    adopted = deepcopy(reopened.head())
    with journal.repo.database.read_transaction() as tx:
        assert (
            one(tx, "SELECT count(*) AS n FROM runtime_records WHERE project_id=:p", p=journal.project)["n"]
            == count
        )

    def no_adoption(value):
        raise AssertionError("legacy history was replayed twice")

    monkeypatch.setattr(reopened, "adopt_head", no_adoption)
    assert status(reopened)["state"] == "in_progress" and reopened.head() == adopted
    assert advance(reopened, provider)["state"] == "in_progress"


@pytest.mark.parametrize("submitted", [False, True])
def test_first_resume_adopts_legacy_archive_without_prior_status(research, submitted):
    provider = Provider(response(), response())
    if submitted:
        assert advance(research, provider)["state"] == "in_progress"
    with research.repo.database.transaction() as tx:
        query(
            tx,
            "DELETE FROM hosted_research_heads WHERE project_id=:p AND run_id=:r",
            p=research.project,
            r=research.run_id,
        )

    # A worker resuming directly must see its own adoption inside the bounded read.
    result = advance(reopen(research), provider)
    assert result["state"] == "in_progress"
    assert result["submissions"] == 1
    assert [action for action, _ in provider.calls] == (["submit", "get"] if submitted else ["submit"])
    assert research.head()["exchanges"] == len(provider.calls)


def test_head_rechecks_project_and_current_receipt_access(research, producer):
    journal = research
    advance(journal, Provider(response()))
    stranger = ResearchJournal(
        Repository(journal.repo.database, journal.repo.objects, uuid4()), journal.project, journal.run_id
    )
    with pytest.raises(AccessDenied):
        status(stranger)
    receipt = journal.get("exchange:1:receipt")
    anchor = journal.repo.create(
        journal.project,
        "Policy",
        dict(policy_kind="data", rules=dict(fixture=True)),
        producer=producer,
        operation_id=uuid4(),
    )
    event = DependencyLedger(journal.repo).invalidate(
        journal.project,
        anchor.ref,
        reason="Independent live receipt SHA denial fixture",
        category="quality",
    )
    with journal.repo.database.transaction() as tx:
        query(
            tx,
            "INSERT INTO blob_access_revocations VALUES(:p,:sha,:event,'Head receipt denial')",
            p=journal.project,
            sha=receipt["raw_response_blob"]["sha256"],
            event=event,
        )
    with pytest.raises(AccessDenied):
        status(reopen(journal))
    with pytest.raises(AccessDenied):
        reopen(journal).bytes("exchange:1:receipt", receipt["raw_response_blob"])


def test_viewer_can_adopt_legacy_status_but_cannot_advance(research):
    journal = research
    advance(journal, Provider(response()))
    viewer = uuid4()
    with journal.repo.database.transaction() as tx:
        query(tx, "INSERT INTO project_members VALUES(:p,:a,'viewer')", p=journal.project, a=viewer)
        query(
            tx,
            "DELETE FROM hosted_research_heads WHERE project_id=:p AND run_id=:r",
            p=journal.project,
            r=journal.run_id,
        )
    reader = ResearchJournal(
        Repository(journal.repo.database, journal.repo.objects, viewer), journal.project, journal.run_id
    )
    assert status(reader)["state"] == "in_progress"
    assert journal.head()["exchanges"] == 1
    provider = Provider()
    with pytest.raises(AccessDenied):
        advance(reader, provider)
    assert not provider.calls


def test_fresh_completion_uses_the_just_committed_body_once(research, monkeypatch):
    journal = research
    reads = []
    load = journal.bytes

    def track(key, ref):
        reads.append(key)
        return load(key, ref)

    monkeypatch.setattr(journal, "bytes", track)
    provider = Provider(
        response(
            "completed",
            steps=[dict(type="model_output", content=[dict(type="text", text="Complete report")])],
        )
    )
    assert advance(journal, provider)["state"] == "completed"
    assert reads == ["manifest"]
    assert (
        journal.get("result")["raw_response_blob"] == journal.get("exchange:1:receipt")["raw_response_blob"]
    )
    assert advance(reopen(journal), provider)["state"] == "completed"
    assert len(provider.calls) == 1
