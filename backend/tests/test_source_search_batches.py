"""Grouped document publication, exact reads and live index authorization."""

from contextlib import contextmanager
from types import SimpleNamespace
from uuid import uuid4

import numpy as np
import pytest
from sqlalchemy import event

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied, Conflict
from podgen.persistence.blob_batch import save_blobs
from podgen.persistence.database import query
from podgen.persistence.text_source import text_projections, verified_text
from podgen.retrieval import RetrievalUnavailable
from podgen.retrieval.config import streaming_profile
from podgen.retrieval.streaming_build import InferenceBatch
from podgen.runtime.editorial.streaming_search_index import StreamingSearchIndex
from podgen.sources.material_requests import SourceAdmission
from podgen.writing.source_tools import SourceCorpus
from tests.source_search_support import TinyModels
from tests.support.model_step_publication import create_run
from tests.support.reusable_source_documents import document
from tests.support.runtime_operation_boundaries import RemoteStore
from tests.support.source_search_index import admitted


@contextmanager
def capture(repo):
    statements = []

    def observe(connection, cursor, sql, params, context, many):
        statements.append(sql)

    event.listen(repo.database.engine, "before_cursor_execute", observe)
    try:
        yield statements
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", observe)


def bound_corpus(repo, scope, monkeypatch, count, *, defer_indexing=False):
    journal, command, _ = create_run(repo, scope)
    project, run = scope[0], command.run_id
    values = [
        (f"Sample {i} bacteria record and field observations. ".encode(), "text/plain") for i in range(count)
    ]
    blobs = save_blobs(repo, project, values)
    source = RuntimeRef(record_kind="user_input", record_id=uuid4())
    repo.append_runtime(project, source, dict(blobs=[blob.model_dump(mode="json") for blob in blobs]))
    journal.execution.prepare(run, generation=[source])
    profile = streaming_profile()
    index = StreamingSearchIndex(journal, run, profile)
    packet = SimpleNamespace(documents=[], dossier=SimpleNamespace(knowledge_cards=[]))
    materials = SimpleNamespace(packet=packet, documents=[], runtime_admissions=[])
    for i, blob in enumerate(blobs, 1):
        text = verified_text(repo, project, source, blob)
        text.bind_execution(journal.execution, run)
        materials.runtime_admissions.append(SourceAdmission(f"S{i}", "Source", text, blob.sha256, source))
    models = TinyModels()
    monkeypatch.setattr("podgen.retrieval.streaming.models", lambda _: models)
    with capture(repo) as statements:
        corpus = SourceCorpus(materials, retrieval=profile, index=index, defer_indexing=defer_indexing)
    corpus.bind_execution(journal.execution, run)
    return corpus, models, statements


def test_bounded_setup_and_tools_share_decisions_and_keep_separate_rankings(repo, scope, monkeypatch):
    corpus, models, startup = bound_corpus(repo, scope, monkeypatch, 16)
    assert models.embedded == 16
    claims = [sql for sql in startup if "INSERT INTO source_search_documents" in sql]
    assert len(claims) == 1
    commits = [sql for sql in startup if "INSERT INTO source_search_document_chunks" in sql]
    assert len(commits) == 2
    assert all("AS allowed" in sql for sql in [*claims, *commits])
    assert len(startup) <= 20
    with capture(repo) as reading:
        result = corpus.execute("read_source", dict(source_id="S1", start=0, end=8), read_id="E1")
    assert result["passage"]["text"] == "Sample 0"
    assert len(reading) == 2
    arguments = dict(query="bacteria", within=None, offset=0, result_version=None)
    with capture(repo) as searching:
        hits = corpus.execute("search_sources", arguments, read_id="E2")
    assert sum("JOIN source_search_document_chunks" in sql for sql in searching) == 1
    assert len(searching) <= 10
    assert hits["hits"] and hits["result_version"]
    ranked = corpus.last_search_diagnostics["ranked"]
    assert set(ranked[0]["branch_ranks"]) == {"dense", "lexical", "exact"}
    emitted = models.embedded
    saved = corpus.execute(
        "search_sources", dict(arguments, result_version=hits["result_version"]), read_id="E3"
    )
    assert saved == hits and models.embedded == emitted


def test_writing_runs_share_vectors_but_each_manifest_owns_its_pages(repo, scope, monkeypatch):
    first, _, _ = bound_corpus(repo, scope, monkeypatch, 1)
    args = dict(query="bacteria", within=None, offset=0, result_version=None)
    page = first.execute("search_sources", args, read_id="E1")
    second, models, _ = bound_corpus(repo, scope, monkeypatch, 1)
    assert models.embedded == 0
    with pytest.raises(Conflict, match="source_search_result_version_mismatch"):
        second.execute("search_sources", dict(args, result_version=page["result_version"]), read_id="E2")
    assert second.execute("search_sources", args, read_id="E3")["hits"]
    with repo.database.transaction() as tx:
        assert (
            query(
                tx,
                """SELECT count(*) FROM source_search_results r
            JOIN evaluation_writing_runs w ON w.project_id=r.project_id AND w.manifest_id=r.shared_input_record_id
            WHERE r.project_id=:p""",
                p=scope[0],
            ).scalar_one()
            == 2
        )


def test_writer_indexes_once_on_first_ranked_query(repo, scope, monkeypatch):
    corpus, models, startup = bound_corpus(repo, scope, monkeypatch, 3, defer_indexing=True)
    assert not any("INSERT INTO source_search_documents" in sql for sql in startup)
    args = dict(query="", within=None, offset=0, result_version=None)
    assert corpus.execute("search_sources", args, read_id="E1")["total_hits"] == 3
    assert corpus.execute("read_source", dict(source_id="S1", start=0, end=8), read_id="E2")["passage"]
    corpus.refresh()
    assert models.embedded == 0
    hits = corpus.execute("search_sources", dict(args, query="bacteria"), read_id="E3")
    assert hits["hits"] and models.embedded >= 3
    count = models.embedded
    replay = dict(args, query="bacteria", result_version=hits["result_version"])
    assert corpus.execute("search_sources", replay, read_id="E4") == hits
    assert models.embedded == count


@pytest.mark.parametrize("defer_indexing", [True, False])
def test_locked_read_releases_before_remote_io_and_rechecks_on_return(
    repo, scope, monkeypatch, defer_indexing
):
    corpus, _, _ = bound_corpus(repo, scope, monkeypatch, 1, defer_indexing=defer_indexing)

    def revoke():
        with repo.database.transaction() as tx:
            query(
                tx,
                "DELETE FROM project_members WHERE project_id=:p AND actor_id=:a",
                p=scope[0],
                a=repo.actor_id,
            )

    repo.objects = RemoteStore(repo, revoke)
    with text_projections(), pytest.raises(AccessDenied):
        corpus.execute("read_source", dict(source_id="S1", start=0, end=8), read_id="E1")
    assert repo._read_authorization.get() is None
    for name, args in (
        ("read_source", dict(source_id="S2", start=0, end=None)),
        ("read_material", {}),
        ("search_sources", dict(query="", within=None, offset=0, result_version=None)),
        ("search_sources", {}),
    ):
        with pytest.raises(AccessDenied):
            corpus.execute(name, args, read_id="E2")


def test_stale_cursor_rolls_back_every_sibling_in_one_publication(repo, scope):
    journal, ref = admitted(repo, scope[0])
    index = StreamingSearchIndex(journal, ref, streaming_profile())
    docs = [(f"S{i}", document(f"Source {i} observation"), "en") for i in range(2)]
    updates = [
        InferenceBatch(key, doc, code, 0, 8, [(0, 8)], [doc.text[:8]], np.eye(1, 384))
        for key, doc, code in docs
    ]
    with index.claim_documents(docs):
        index.append_batches(updates[:1])
        with pytest.raises(RetrievalUnavailable, match="source_search_build_cursor_changed"):
            index.append_batches(updates)
        with repo.database.read_transaction() as tx:
            states = query(
                tx,
                "SELECT cursor_position,chunk_count FROM source_search_documents "
                "WHERE project_id=:p ORDER BY cursor_position",
                p=scope[0],
            )
            assert list(states) == [(0, 0), (8, 1)]
        index.append_batches(updates[1:])


def test_partial_lock_attempt_releases_every_new_session_lock(repo, scope):
    journal, ref = admitted(repo, scope[0])
    first = StreamingSearchIndex(journal, ref, streaming_profile())
    second = StreamingSearchIndex(journal, ref, streaming_profile())
    docs = [(f"S{i}", document(f"Source {i} observation"), "en") for i in range(2)]
    with first.document(*docs[0]):
        with pytest.raises(RetrievalUnavailable, match="document_build_busy"), second.claim_documents(docs):
            pytest.fail("second builder cannot acquire the complete set")
        # Hold the returned session to prevent a reentrant lock on the same PostgreSQL backend.
        with repo.database.engine.connect(), second.document(*docs[1]) as state:
            assert not state["completed"]


def test_large_document_does_not_hold_locks_for_unrelated_short_documents():
    from podgen.retrieval.streaming_build import _claims

    docs = [(f"S{i}", document("a" * length), "en") for i, length in enumerate([10, 20, 700_000, 30, 40])]
    search = SimpleNamespace(profile=streaming_profile(), index=SimpleNamespace(claim_documents=lambda: None))
    assert [[source for source, _, _ in group] for group in _claims(search, docs)] == [
        ["S0", "S1"],
        ["S2"],
        ["S3", "S4"],
    ]


def test_fresh_public_read_cannot_reuse_an_older_outer_role(repo, scope):
    from podgen.persistence.read_authorization import read_connection, read_operation

    with read_operation(repo):
        with read_connection(repo) as tx:
            assert repo.authorize_project(tx, scope[0]) == "owner"
        with repo.database.transaction() as tx:
            query(
                tx,
                "DELETE FROM project_members WHERE project_id=:p AND actor_id=:a",
                p=scope[0],
                a=repo.actor_id,
            )
        with read_operation(repo, fresh=True), read_connection(repo) as tx, pytest.raises(AccessDenied):
            repo.authorize_project(tx, scope[0])


def test_prepared_scope_checks_project_hash_denial_before_every_write(repo, scope, producer, monkeypatch):
    from io import BytesIO

    from tests.authorization_helpers import withdraw_blob

    corpus, _, _ = bound_corpus(repo, scope, monkeypatch, 1)
    index = corpus.retrieval.index
    doc = document("Separate projection outside the original set.")
    blob = repo.save_blob(scope[0], BytesIO(doc.text.encode()), "text/plain")
    index.begin_document("S2", doc, "en")
    withdraw_blob(repo, scope[0], blob)
    # A still-readable execution set is insufficient after project-local withdrawal.
    corpus._authorize_materials()
    with pytest.raises(AccessDenied):
        index.begin_document("S3", document("Other input."), "en")
    with pytest.raises(AccessDenied):
        index.append_batch("S2", doc, [], "en", [], previous=0, cursor=len(doc.text), texts=[])
    with pytest.raises(AccessDenied):
        index.result("b" * 64, dict(query="revoked"), [])
    with repo.database.read_transaction() as tx:
        assert not query(tx, "SELECT 1 FROM source_search_results WHERE project_id=:p", p=scope[0]).first()
    assert "S3" not in index.document_keys


def test_competing_result_publications_return_the_same_saved_json(repo, scope, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    corpus, _, _ = bound_corpus(repo, scope, monkeypatch, 1)
    index = corpus.retrieval.index
    ready = Barrier(2, timeout=5)
    key, request = "a" * 64, dict(query="bacteria", within=None)

    def publish(rank):
        ready.wait()
        return index.result(key, request, [dict(rank=rank)])

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(publish, (1, 2))
    assert first == second == index.result(key, request)
    assert first in ([dict(rank=1)], [dict(rank=2)])
    with pytest.raises(Conflict, match="source_search_result_binding_changed"):
        index.result(key, dict(query="changed"), [])


def test_publication_waiting_for_withdrawal_reads_the_committed_denial(repo, scope, producer, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from time import monotonic, sleep

    from podgen.persistence.privacy import withdraw_source
    from tests.factories import Factory

    anchor = Factory(repo, *scope, producer).make(
        "Policy", dict(policy_kind="data", rules=dict(fixture=True))
    )
    withdrawal = withdraw_source(repo, scope[0], anchor.ref, reason="SYNTHETIC independent byte revocation")
    corpus, _, _ = bound_corpus(repo, scope, monkeypatch, 1)
    index = corpus.retrieval.index
    with ThreadPoolExecutor(max_workers=1) as pool:
        with repo.database.transaction() as tx:
            # The withdrawal trigger locks the project without changing the project row.
            query(
                tx,
                "INSERT INTO blob_access_revocations VALUES(:p,:sha,:event,'SYNTHETIC revoked text')",
                p=scope[0],
                sha=corpus.documents["S1"].text.blob.sha256,
                event=withdrawal,
            )
            pending = pool.submit(index.result, "c" * 64, dict(query="blocked"), [])
            deadline = monotonic() + 5
            while not query(
                tx,
                """SELECT 1 FROM pg_stat_activity WHERE datname=current_database()
                   AND pg_backend_pid()=ANY(pg_blocking_pids(pid))""",
            ).first():
                assert monotonic() < deadline
                sleep(0.01)
        with pytest.raises(AccessDenied):
            pending.result(timeout=5)
