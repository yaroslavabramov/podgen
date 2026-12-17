import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic, sleep
from uuid import uuid4

import pytest
from sqlalchemy import event
from sqlalchemy.exc import DBAPIError

from podgen.domain.contracts.common import BlobRef, RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.persistence.database import one, query
from podgen.persistence.repository import Repository
from podgen.research.hosted.contracts import Approval, GeminiProfile, ResearchConfig
from podgen.research.hosted.journal import ResearchJournal
from podgen.research.hosted.service import advance, approve, prepare
from tests.hosted_research_support import Provider, response


def test_research_journal_survives_reopen_and_enforces_project_scope(repo, scope, monkeypatch):
    project, _ = scope
    run = uuid4()
    production_repo = Repository(repo.database, repo.objects, repo.actor_id)
    journal = ResearchJournal(production_repo, project, run)
    monkeypatch.setenv("RESEARCH_FIXTURE_KEY", "fixture")
    config = ResearchConfig(
        run_id=run,
        assignment={
            "user_request": "Тема исследования",
            "output_language": "ru",
            "scope": {"source_mode": "open_web"},
        },
        instructions="Research this topic.",
        profile=GeminiProfile(agent="deep-research-preview-04-2026", credential_env="RESEARCH_FIXTURE_KEY"),
    )
    manifest = prepare(journal, config)
    approve(
        journal,
        Approval(
            request_hash=manifest["request_hash"],
            reason="Fixture approval",
            accepts_variable_provider_cost=True,
        ),
    )
    raw = response(
        "completed", steps=[dict(type="model_output", content=[dict(type="text", text="Полный отчёт.")])]
    )
    provider = Provider(response(), raw)
    assert advance(journal, provider)["state"] == "in_progress"
    reopened = ResearchJournal(production_repo, project, run)
    assert advance(reopened, provider)["state"] == "completed"
    assert [name for name, _ in provider.calls] == ["submit", "get"]
    result = reopened.get("result")
    assert reopened.bytes("result", result["report_text_blob"]).decode() == "Полный отчёт."
    assert json.loads(reopened.bytes("result", result["raw_response_blob"]))["id"] == "job/one"
    stranger = ResearchJournal(Repository(repo.database, repo.objects, uuid4()), project, run)
    with pytest.raises(AccessDenied):
        stranger.get("result")
    with pytest.raises(AccessDenied):
        production_repo.read_runtime_blob(
            project, reopened.ref("manifest"), BlobRef.model_validate(result["report_text_blob"])
        )


def test_research_publication_retries_after_concurrent_demotion(repo, scope):
    project = scope[0]
    journal = ResearchJournal(repo.for_purpose("generation"), project, uuid4())
    fences = []
    started = Event()

    def observe(conn, cursor, statement, parameters, context, many):
        if "UPDATE projects SET validity_version=validity_version WHERE" in statement:
            fences.append(conn.connection.dbapi_connection.info.backend_pid)
            started.set()

    event.listen(repo.database.engine, "before_cursor_execute", observe)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            with repo.database.transaction() as blocker:
                holder = one(
                    blocker,
                    "SELECT pg_backend_pid() AS pid FROM projects WHERE project_id=:p FOR UPDATE",
                    p=project,
                )
                pending = pool.submit(journal.create_manifest, dict(request={"assignment": "synthetic"}))
                assert started.wait(5)
                deadline = monotonic() + 5
                while (
                    holder["pid"]
                    not in one(blocker, "SELECT pg_blocking_pids(:pid) AS blockers", pid=fences[0])[
                        "blockers"
                    ]
                ):
                    assert monotonic() < deadline, "writer never reached the project fence"
                    sleep(0.01)
                # The blocked writer must not already have locked the member.
                params = dict(p=project, a=repo.actor_id)
                query(
                    blocker,
                    "SELECT 1 FROM project_members WHERE project_id=:p AND actor_id=:a FOR UPDATE NOWAIT",
                    **params,
                )
                query(
                    blocker,
                    "UPDATE project_members SET role='viewer' WHERE project_id=:p AND actor_id=:a",
                    **params,
                )
            with pytest.raises(AccessDenied):
                pending.result(timeout=5)
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", observe)
    assert len(fences) == 2
    assert journal.head() is None and journal.get("manifest") is None


def test_research_publication_locks_membership_and_rechecks_on_replay(repo, scope):
    project = scope[0]
    journal = ResearchJournal(repo, project, uuid4())
    params = dict(p=project, a=repo.actor_id)
    member_reads = []

    def observe(conn, cursor, statement, parameters, context, many):
        if "SELECT role FROM project_members" in statement:
            member_reads.append(statement)
        if statement.startswith("INSERT INTO runtime_records"):
            with pytest.raises(DBAPIError) as failure, repo.database.transaction() as concurrent:
                query(
                    concurrent,
                    "SELECT 1 FROM project_members WHERE project_id=:p AND actor_id=:a FOR UPDATE NOWAIT",
                    **params,
                )
            assert failure.value.orig.sqlstate == "55P03"

    with repo.database.transaction() as tx:
        query(tx, "UPDATE project_members SET role='editor' WHERE project_id=:p AND actor_id=:a", **params)
    journal.create_manifest(dict(request={"assignment": "synthetic"}))
    result = dict(manifest=journal.ref("manifest").model_dump(mode="json"))
    event.listen(repo.database.engine, "before_cursor_execute", observe)
    try:
        journal.put("result", result)
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", observe)
    assert len(member_reads) == 1 and "FOR SHARE" in member_reads[0]
    with repo.database.transaction() as tx:
        query(tx, "DELETE FROM project_members WHERE project_id=:p AND actor_id=:a", **params)
    with pytest.raises(AccessDenied):
        journal.put("result", result)


def test_new_and_replayed_research_records_require_public_dependencies(repo, scope):
    project = scope[0]
    journal = ResearchJournal(repo, project, uuid4())
    source = dict(blob=journal.blob(b"formerly public", "text/plain"))
    ref = journal.put("source", source)
    result = dict(source=ref.model_dump(mode="json"))
    journal.put("result", result)
    private = RuntimeRef(record_kind="tool_execution", record_id=uuid4())
    repo.append_runtime(project, private, source, audience="evaluator")

    assert journal.get("result") == result  # The evaluator still has archive access.
    for key in ("result", "another"):
        with pytest.raises(AccessDenied):
            journal.put(key, result)
    assert journal.get("another") is None


def test_handoff_and_request_rollback_together(repo, scope, monkeypatch):
    project = scope[0]
    child = ResearchJournal(repo, project, uuid4())
    parent = ResearchJournal(repo, project, uuid4())
    link = (parent.ref("handoff"), dict(request_ref=child.ref("manifest").model_dump(mode="json")))
    value = dict(request={"assignment": "synthetic"})

    def interrupt(*args):
        raise RuntimeError("interrupted before research head")

    with monkeypatch.context() as patch:
        patch.setattr(child, "_insert_head", interrupt)
        with pytest.raises(RuntimeError, match="interrupted before research head"):
            child.create_manifest(value, handoff=link)
    assert child.head() is None
    assert child.get("manifest") is None
    assert parent.get("handoff") is None

    manifest = child.create_manifest(value, handoff=link)
    assert child.get("manifest") == manifest
    assert parent.get("handoff") == link[1]
    assert child.head()["revision"] == 0


def test_private_parent_blocks_entire_research_handoff(repo, scope):
    project = scope[0]
    child = ResearchJournal(repo, project, uuid4())
    parent = ResearchJournal(repo, project, uuid4())
    ref = parent.ref("private")
    repo.append_runtime(project, ref, dict(assignment="private"), audience="evaluator")
    handoff = dict(
        request_ref=child.ref("manifest").model_dump(mode="json"),
        parent_report_ref=ref.model_dump(mode="json"),
    )
    with pytest.raises(AccessDenied):
        child.create_manifest(dict(request={"assignment": "test"}), handoff=(parent.ref("handoff"), handoff))
    assert child.head() is None
    assert child.get("manifest") is None and parent.get("handoff") is None


def test_report_registration_rolls_back_with_interrupted_publication(repo, scope, monkeypatch):
    from hashlib import sha256

    project = scope[0]
    journal = ResearchJournal(repo, project, uuid4())
    append = journal._append
    text = "report " + str(uuid4())

    def interrupt(tx, records):
        append(tx, records)
        raise RuntimeError("report interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(journal, "_append", interrupt)
        with pytest.raises(RuntimeError, match="report interrupted"):
            journal.publish_report(text, dict(status="completed"))
    assert journal.get("result") is None
    with repo.database.read_transaction() as tx:
        assert (
            one(
                tx,
                "SELECT 1 FROM blobs WHERE project_id=:p AND sha256=:sha",
                p=project,
                sha=sha256(text.encode()).hexdigest(),
            )
            is None
        )
    journal.publish_report(text, dict(status="completed"))
    assert journal.bytes("result", journal.get("result")["report_text_blob"]) == text.encode()
