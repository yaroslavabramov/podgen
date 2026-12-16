"""Public batch reads share authorization while preserving scalar access semantics."""

from uuid import uuid4

import pytest
from sqlalchemy import event

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied, ContractError
from podgen.persistence.repository import Repository
from podgen.research.hosted.journal import ResearchJournal
from podgen.runtime.evaluation.audio.journal import AudioJournal
from tests.authorization_helpers import withdraw_blob
from tests.support.read_authorization import diamond


def test_batch_reads_requested_bodies_in_order_without_caching_payloads(repo, scope):
    from podgen.persistence.access_facts import access_facts
    from podgen.persistence.read_authorization import read_operation

    project, _ = scope
    root, leaf, _, _ = diamond(repo, project, depth=4)
    expected = [repo.get_runtime(project, ref) for ref in (leaf, root, leaf)]
    fetched = []

    def capture(conn, cursor, sql, parameters, context, many):
        if "SELECT record_id,payload FROM runtime_records" in sql:
            fetched.extend(parameters["ids"])

    event.listen(repo.database.engine, "before_cursor_execute", capture)
    try:
        with read_operation(repo):
            assert repo.get_runtime_many(project, [leaf, root, leaf]) == expected
            state = repo._read_authorization.get()
            facts = access_facts(repo, state.transaction)
            assert all("payload" not in row for row in facts.runtimes.rows.values())
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", capture)
    assert set(fetched) == {leaf.record_id, root.record_id} and len(fetched) == 2
    assert repo.get_runtime_many(project, []) == []
    with pytest.raises(ContractError, match="runtime_read_batch_too_large"):
        repo.get_runtime_many(project, [leaf] * 65)


def test_batch_fails_atomically_and_rechecks_withdrawal_and_purpose(repo, scope):
    project, _ = scope
    root, leaf, blob, _ = diamond(repo, project, depth=2)
    assert repo.get_runtime_many(project, [root, leaf])
    with pytest.raises(AccessDenied):
        repo.get_runtime_many(project, [root, RuntimeRef(record_kind="user_input", record_id=uuid4())])
    with pytest.raises(AccessDenied):
        repo.get_runtime_many(project, [RuntimeRef(record_kind="tool_execution", record_id=leaf.record_id)])
    secret = RuntimeRef(record_kind="tool_execution", record_id=uuid4())
    repo.append_runtime(project, secret, dict(secret="SYNTHETIC evaluator bytes"), audience="evaluator")
    public = Repository(repo.database, repo.objects, repo.actor_id, purpose="generation")
    with pytest.raises(AccessDenied):
        public.get_runtime_many(project, [leaf, secret])
    withdraw_blob(repo, project, blob)
    with pytest.raises(AccessDenied):
        repo.get_runtime_many(project, [root, leaf])


@pytest.mark.parametrize("warm", [False, True])
def test_outsider_cannot_trigger_dependency_reads_or_refresh(repo, scope, warm):
    from podgen.persistence.database import query
    from podgen.persistence.runtime_graph import runtime_graph

    project = scope[0]
    root, *_ = diamond(repo, project, depth=2)
    outsider = Repository(repo.database, repo.objects, uuid4())
    plans = []

    def capture(conn, cursor, sql, parameters, context, many):
        if "runtime_records" in sql or "semantic_execution_links" in sql:
            with cursor.connection.cursor() as probe:
                probe.execute("EXPLAIN (ANALYZE, FORMAT JSON) " + sql, parameters)
                plans.append(probe.fetchone()[0][0]["Plan"])

    with runtime_graph(repo):
        if warm:
            repo.get_runtime(project, root)
            with repo.database.transaction() as tx:
                query(
                    tx,
                    "DELETE FROM project_members WHERE project_id=:p AND actor_id=:actor",
                    p=project,
                    actor=repo.actor_id,
                )
            outsider = repo
        event.listen(repo.database.engine, "before_cursor_execute", capture)
        try:
            for check in (
                outsider.authorize_runtime_many,
                outsider.get_runtime_many,
                outsider.get_existing_runtimes,
            ):
                with pytest.raises(AccessDenied):
                    check(project, [root])
        finally:
            event.remove(repo.database.engine, "before_cursor_execute", capture)

    def scans(node):
        if "Relation Name" in node:
            yield node
        for child in node.get("Plans", []):
            yield from scans(child)

    # The combined SQL mentions dependencies, but PostgreSQL must not even
    # enter their scans without a member.
    with pytest.raises(AccessDenied):
        outsider.get_existing_runtimes(project, [RuntimeRef(record_kind="tool_execution", record_id=uuid4())])
    assert len(plans) == 3
    for plan in plans:
        assert {s["Relation Name"] for s in scans(plan) if s["Actual Loops"]} == {"project_members"}


def test_optional_checkpoints_use_the_authorization_graph_for_presence(repo, scope):
    project = scope[0]
    journal = ResearchJournal(repo.for_purpose("generation"), project, uuid4())
    journal.put("present", dict(value=1))
    repo.append_runtime(project, journal.ref("private"), dict(value=2), audience="evaluator")
    wrong_kind = RuntimeRef(record_kind="user_input", record_id=journal.ref("wrong").record_id)
    repo.append_runtime(project, wrong_kind, dict(value=3))
    statements = []

    def capture(conn, cursor, sql, parameters, context, many):
        statements.append(sql)

    event.listen(repo.database.engine, "before_cursor_execute", capture)
    try:
        assert journal.get_many(["missing"]) == {}
        assert not any("record_id,payload FROM runtime_records" in sql for sql in statements)
        assert journal.get_many(["missing", "present", "present"]) == {"present": dict(value=1)}
        assert not any("SELECT record_id FROM runtime_records" in sql for sql in statements)
        assert sum("record_id,payload FROM runtime_records" in sql for sql in statements) == 1
        statements.clear()
        for inaccessible in ("private", "wrong"):
            with pytest.raises(AccessDenied):
                journal.get_many(["present", *map(str, range(63)), inaccessible])
        assert not any("record_id,payload FROM runtime_records" in sql for sql in statements)
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", capture)


def test_audio_checkpoints_retain_order_and_fail_closed_on_mistyped_ids(repo, scope):
    journal = AudioJournal(repo, scope[0], uuid4())
    journal.put("sample", {"label": "test"})
    wrong = RuntimeRef(record_kind="user_input", record_id=journal.ref("other").record_id)
    repo.append_runtime(scope[0], wrong, {"label": "private"})
    sql = []

    def capture(conn, cursor, statement, parameters, context, many):
        sql.append(statement)

    event.listen(repo.database.engine, "before_cursor_execute", capture)
    try:
        value = {"label": "test"}
        assert journal.get_many(["sample", "missing", "sample"]) == [value, None, value]
        assert not any("SELECT record_id FROM runtime_records" in s for s in sql)
        assert sum("record_id,payload FROM runtime_records" in s for s in sql) == 1
        sql.clear()
        with pytest.raises(AccessDenied):
            journal.get_many(["sample", "other"])
        with pytest.raises(AccessDenied):
            AudioJournal(repo.for_purpose("generation"), scope[0], journal.run_id).get("missing")
        assert not any("record_id,payload FROM runtime_records" in s for s in sql)
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", capture)


def test_outer_read_observes_publication_and_later_private_alias(repo, scope):
    project = scope[0]
    journal = ResearchJournal(repo.for_purpose("generation"), project, uuid4())
    value = dict(blob=journal.blob(b"new public bytes", "text/plain"))
    with journal.read_operation():
        assert journal.get("new") is None
        journal.put("new", value)
        assert journal.get("new") == value
        repo.append_runtime(project, journal.ref("private"), value, audience="evaluator")
        with pytest.raises(AccessDenied):
            journal.get("new")


@pytest.mark.parametrize("read", ["authorize_runtime_many", "get_runtime_many", "get_existing_runtimes"])
def test_refresh_rechecks_the_original_roots_even_for_an_iterator(repo, scope, monkeypatch, read):
    from podgen.persistence.execution import inputs
    from podgen.persistence.execution.live import StaleInputs
    from podgen.persistence.scope import ScopeAccess

    project = scope[0]
    root, _, blob, _ = diamond(repo, project, depth=2)
    runtime = ScopeAccess.runtime
    set_id = uuid4()
    refreshed = []

    def stale_once(self, tx, owner, ref):
        if not refreshed:
            raise StaleInputs(project, [set_id])
        return runtime(self, tx, owner, ref)

    def refresh(repo, owner, sets):
        refreshed.extend(sets)
        withdraw_blob(repo, owner, blob)

    monkeypatch.setattr(ScopeAccess, "runtime", stale_once)
    monkeypatch.setattr(inputs, "refresh_stale", refresh)
    with pytest.raises(AccessDenied):
        getattr(repo, read)(project, iter([root]))
    assert refreshed == [set_id]
