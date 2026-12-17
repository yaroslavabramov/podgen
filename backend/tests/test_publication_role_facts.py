"""Joined or locked memberships stay in their own snapshot, never across withdrawals."""

from io import BytesIO
from uuid import uuid4

import pytest
from sqlalchemy import event

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.episodes.production.journal import ProductionJournal
from podgen.persistence.access_facts import access_facts
from podgen.persistence.archive_authorization import archive_write
from podgen.persistence.database import query
from podgen.persistence.read_authorization import (
    authorized_read,
    invalidate_publication_facts,
    read_connection,
)
from podgen.persistence.repository import Repository
from podgen.persistence.runtime_publication import append_evaluation_batch
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.editorial.source_search_access import IndexAccess
from tests.episode_production_support import setup_episode


def test_episode_reader_role_is_local_to_the_joined_actor_project_and_snapshot(
    repo, scope, producer, monkeypatch
):
    config, runner, *_ = setup_episode(repo, scope, producer, monkeypatch, enable_browser=False)
    project, journal = scope[0], runner.journal
    saved = journal.prepare(config)
    stranger = Repository(repo.database, repo.objects, uuid4(), purpose="evaluation")
    with read_connection(repo) as tx:
        assert journal.read(tx=tx) == saved
        assert access_facts(repo, tx).roles == {project: dict(role="owner")}
        for reader, owner in (
            (stranger, project),
            (repo, uuid4()),
            (repo.for_purpose("generation"), project),
        ):
            with pytest.raises(AccessDenied):
                ProductionJournal(reader, owner, config.run_id).read(tx=tx)
    with repo.database.transaction() as tx:
        query(
            tx, "DELETE FROM project_members WHERE project_id=:p AND actor_id=:a", p=project, a=repo.actor_id
        )
    with read_connection(repo) as tx:
        with pytest.raises(AccessDenied):
            journal.read(tx=tx)
        with pytest.raises(AccessDenied):
            repo.authorize_project(tx, project)


@pytest.mark.parametrize("boundary", ["archive", "index"])
def test_locked_role_is_not_selected_again_in_same_transaction(repo, scope, boundary):
    project, _ = scope
    journal = WritingJournal(repo, project)
    ref = RuntimeRef(record_kind="user_input", record_id=uuid4())
    repo.append_runtime(project, ref, dict(synthetic=True))
    blob = repo.save_blob(project, BytesIO(b"private attachment"), "text/plain")
    roles = []

    def capture(conn, cursor, sql, parameters, context, many):
        if "SELECT role FROM project_members" in sql:
            roles.append(sql)

    def write(tx):
        journal.authorize(tx)
        for purpose in ("generation", "evaluation"):
            reader = repo.for_purpose(purpose)
            with authorized_read(reader, tx):
                assert reader.authorize_project(tx, project) == "owner"
        append_evaluation_batch(
            repo,
            tx,
            project,
            [
                (
                    RuntimeRef(record_kind="tool_execution", record_id=uuid4()),
                    dict(parent=ref.model_dump(mode="json"), blob=blob.model_dump(mode="json")),
                    False,
                )
            ],
        )
        # Publishing private bytes changes access while the project role stays locked.
        journal.authorize(tx)
        facts = access_facts(repo, tx)
        assert facts.roles == {project: dict(role="owner")}
        assert not facts.runtimes.rows and not facts.artifacts.rows and not facts.blobs.rows

    event.listen(repo.database.engine, "before_cursor_execute", capture)
    try:
        if boundary == "archive":
            archive_write(repo, project, write)
        else:
            with IndexAccess(journal, ref).transaction() as (tx, _):
                journal.authorize(tx)
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", capture)
    assert len(roles) == 1 and "FOR SHARE" in roles[0]
    assert repo._read_authorization.get() is None


def test_locked_role_matches_actor_project_and_transaction_state(repo, scope):
    project = scope[0]
    stranger = Repository(repo.database, repo.objects, uuid4())
    public = repo.for_purpose("generation")

    def write(tx):
        with authorized_read(stranger, tx), authorized_read(public, tx):
            with pytest.raises(AccessDenied):
                stranger.authorize_project(tx, project)
            with pytest.raises(AccessDenied):
                public.authorize_project(tx, uuid4())
            assert public.authorize_project(tx, project) == "owner"
        with tx.begin_nested() as savepoint:
            query(
                tx,
                "UPDATE project_members SET role='viewer' WHERE project_id=:p AND actor_id=:a",
                p=project,
                a=repo.actor_id,
            )
            invalidate_publication_facts(repo, tx)
            with authorized_read(public, tx), pytest.raises(AccessDenied):
                public.authorize_project(tx, project, write=True)
            savepoint.rollback()
        assert repo.authorize_project(tx, project, write=True) == "owner"

    archive_write(repo, project, write)


def test_unlocked_membership_cannot_survive_an_unknown_mutation(repo, scope):
    project = scope[0]
    with repo.database.transaction() as tx, authorized_read(repo, tx):
        facts = access_facts(repo, tx)
        assert repo.authorize_project(tx, project, write=True) == "owner"
        query(
            tx,
            "UPDATE project_members SET role='viewer' WHERE project_id=:p AND actor_id=:a",
            p=project,
            a=repo.actor_id,
        )
        invalidate_publication_facts(repo, tx)
        assert facts.role(project)["role"] == "viewer"
        with pytest.raises(AccessDenied):
            repo.authorize_project(tx, project, write=True)


@pytest.mark.parametrize("boundary", ["archive", "index"])
@pytest.mark.parametrize("withdrawal", ["missing", "demotion"])
def test_next_transaction_observes_missing_or_demoted_locked_member(repo, scope, boundary, withdrawal):
    project, _ = scope
    journal = WritingJournal(repo, project)
    ref = RuntimeRef(record_kind="user_input", record_id=uuid4())
    repo.append_runtime(project, ref, dict(synthetic=True))

    def access():
        if boundary == "archive":
            archive_write(repo, project, lambda tx: journal.authorize(tx))
        else:
            with IndexAccess(journal, ref).transaction():
                pass

    access()
    with repo.database.transaction() as tx:
        query(
            tx,
            "DELETE FROM project_members WHERE project_id=:p AND actor_id=:a"
            if withdrawal == "missing"
            else "UPDATE project_members SET role='editor' WHERE project_id=:p AND actor_id=:a",
            p=project,
            a=repo.actor_id,
        )
    with pytest.raises(AccessDenied):
        access()
    assert repo._read_authorization.get() is None


def test_episode_reads_and_writes_recheck_membership_across_interfaces(repo, scope, producer, monkeypatch):
    from podgen.episodes.production.journal import ProductionJournal
    from podgen.web.store import WebStore
    from tests.episode_production_support import setup_episode

    project, _ = scope
    config, *_ = setup_episode(repo, scope, producer, monkeypatch)
    episode = ProductionJournal(repo, project, config.run_id)
    episode.prepare(config)
    writing = WritingJournal(repo, project)
    web = WebStore(repo, project)
    for role in ("viewer", "operator", "editor", "evaluator", "owner"):
        with repo.database.transaction() as tx:
            query(
                tx,
                "UPDATE project_members SET role=:role WHERE project_id=:p AND actor_id=:a",
                role=role,
                p=project,
                a=repo.actor_id,
            )
        with repo.database.read_transaction() as tx:
            if role in ("viewer", "editor"):
                with pytest.raises(AccessDenied):
                    episode.read()
                with pytest.raises(AccessDenied):
                    episode.prepare(config)
                with pytest.raises(AccessDenied):
                    writing.authorize(tx)
                with pytest.raises(AccessDenied):
                    web.authorize(tx, write=True)
            else:
                assert episode.read() == episode.prepare(config)
                writing.authorize(tx)
                web.authorize(tx, write=True)
    with pytest.raises(AccessDenied):
        ProductionJournal(repo.for_purpose("generation"), project, config.run_id).read()


def test_journal_record_checks_replay_and_locked_member_together(repo, scope):
    from podgen.domain.errors import Conflict

    project = scope[0]
    journal = WritingJournal(repo, project)
    record_id = uuid4()
    statements = []

    def capture(conn, cursor, statement, *args):
        statements.append(statement)

    event.listen(repo.database.engine, "before_cursor_execute", capture)
    try:
        ref = journal.record({"value": "first"}, record_id=record_id)
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", capture)
    # Classification traverses the graph after the immutable row is inserted.
    insert = next(i for i, sql in enumerate(statements) if sql.startswith("INSERT INTO runtime_records"))
    assert insert == 1
    assert "FOR SHARE" in statements[0] and "JOIN runtime_records" in statements[0]
    assert journal.record({"value": "first"}, record_id=record_id) == ref
    with pytest.raises(Conflict, match="runtime_id_reused_with_different_input"):
        journal.record({"value": "changed"}, record_id=record_id)
    with repo.database.transaction() as tx:
        query(
            tx,
            "UPDATE project_members SET role='editor' WHERE project_id=:p AND actor_id=:a",
            p=project,
            a=repo.actor_id,
        )
    with pytest.raises(AccessDenied):
        journal.record({"value": "first"}, record_id=record_id)


def test_shared_read_reuses_membership_only_until_snapshot_release(repo, scope):
    from podgen.persistence.read_authorization import read_operation

    project = scope[0]
    generation = repo.for_purpose("generation")
    stranger = Repository(repo.database, repo.objects, uuid4(), purpose="generation")
    with read_operation(repo, generation, stranger):
        with read_connection(repo) as tx:
            assert repo.authorize_project(tx, project) == "owner"
            assert access_facts(generation, tx).roles[project] == dict(role="owner")
            with pytest.raises(AccessDenied):
                stranger.authorize_project(tx, project)
        with repo.database.transaction() as tx:
            query(
                tx,
                "DELETE FROM project_members WHERE project_id=:p AND actor_id=:a",
                p=project,
                a=repo.actor_id,
            )
        repo._read_authorization.get().owner.release()
        with read_connection(generation) as tx, pytest.raises(AccessDenied):
            generation.authorize_project(tx, project)
