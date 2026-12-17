"""Bounded batches and committed descriptors preserve fresh authorization boundaries."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import event

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.persistence.blob_batch import save_blobs
from podgen.persistence.database import query
from podgen.persistence.execution.descriptors import DescriptorCache
from podgen.persistence.execution.text import authorize_text
from podgen.persistence.source_reading import read_sources
from podgen.persistence.text_source import verified_text
from podgen.runtime.editorial.invocation.gateway import ModelGateway
from tests.support.model_step_publication import run, setup


def test_descriptor_cache_is_bounded_and_does_not_publish_rolled_back_overlay():
    cache = DescriptorCache(max_entries=3, max_bytes=512)
    failed = cache.view()
    failed.put(("parent", "uncommitted"), dict(contract="test"))
    assert cache.get(("parent", "uncommitted")) is None
    for index in range(8):
        view = cache.view()
        view.put(("parent", index), dict(contract="test"))
        view.commit()
    assert len(cache.entries) <= 3 and cache.byte_length <= 512
    assert cache.get(("parent", 0)) is None
    assert cache.get(("parent", 7)) == dict(contract="test")
    cache.remember(("oversized", "x" * 1000), True)
    assert len(cache.entries) <= 3


def test_publication_descriptor_rollback_and_warm_checkpoint_query_bound(repo, scope, monkeypatch):
    from podgen.persistence.private_journal import store as writer

    journal, root, tj, turn, phase, snapshot, manifest, profile, limits, _ = setup(repo, scope)

    def submit(body, **options):
        raise RuntimeError("pause after submission")

    with pytest.raises(RuntimeError, match="pause after submission"):
        run(
            ModelGateway(tj, lambda _: SimpleNamespace(submit=submit)),
            turn,
            profile,
            limits,
            prepared_phase=phase,
            request_snapshot=snapshot,
            manifest_snapshot=manifest,
        )
    turn = tj._row()
    before = dict(journal.execution.current_head(root["run_id"]))
    phase = tj.publication(turn)
    ref = phase.event("failure", data=dict(code="synthetic"))
    original = writer.transaction_scope.verify

    def rollback(*args, **params):
        original(*args, **params)
        raise RuntimeError("synthetic rollback")

    with monkeypatch.context() as patch:
        patch.setattr(writer.transaction_scope, "verify", rollback)
        with pytest.raises(RuntimeError, match="synthetic rollback"):
            phase.commit()
    assert not phase.finished
    assert dict(journal.execution.current_head(root["run_id"])) == before
    with pytest.raises(AccessDenied):
        journal.read(ref)
    phase.commit()
    assert journal.read(ref)["data"]["code"] == "synthetic"
    assert journal.execution.current_head(root["run_id"])["revision"] == before["revision"] + 1

    # The legacy writer is deliberately available to migration fixtures only.
    from importlib.util import find_spec

    assert find_spec("podgen.persistence.execution.store") is None
    assert find_spec("podgen.persistence.execution.control_bundle") is None
    tj.event(turn, "failure", data=dict(code="still synthetic"))
    with repo.database.transaction() as tx:
        query(
            tx, "DELETE FROM project_members WHERE project_id=:p AND actor_id=:a", p=scope[0], a=repo.actor_id
        )
    with pytest.raises(AccessDenied):
        tj.event(turn, "failure", data=dict(code="must deny"))


def test_unrelated_withdrawal_does_not_hide_private_request_with_same_bytes(repo, scope, producer):
    from io import BytesIO

    from podgen.persistence.database import json_text
    from podgen.persistence.privacy import withdraw_source
    from podgen.runtime.editorial.model_turns import TurnJournal

    journal, root, *_ = setup(repo, scope)
    tj = TurnJournal(journal, root, 0)
    body = dict(input=[dict(text="synthetic physical request")])
    alias = repo.save_blob(scope[0], BytesIO(json_text(body).encode()), "application/json")
    owner = repo.create(
        scope[0],
        "Policy",
        dict(policy_kind="data", rules=dict(blob=alias.model_dump(mode="json"))),
        producer=producer,
        operation_id=uuid4(),
    )
    turn = tj.prepare(body)
    ref = tj.event(turn, "failure", data=dict(code="synthetic warmup"))
    assert journal.read(ref)["data"]["code"] == "synthetic warmup"
    assert journal.execution.current_head(root["run_id"])
    withdraw_source(repo, scope[0], owner.ref, reason="synthetic request withdrawal")
    tj.event(turn, "failure", data=dict(code="still independent"))
    assert journal.read(ref)["data"]["code"] == "synthetic warmup"


def test_text_bindings_batch_and_scalar_helper_recheck_fresh_membership(repo, scope):
    journal, root, *_ = setup(repo, scope)
    values = [(f"SYNTHETIC source text {i} {uuid4()}".encode(), "text/plain") for i in range(64)]
    blobs = save_blobs(repo, scope[0], values)
    source = RuntimeRef(record_kind="user_input", record_id=uuid4())
    repo.append_runtime(scope[0], source, dict(blobs=[blob.model_dump(mode="json") for blob in blobs]))
    journal.execution.prepare(root["run_id"], generation=[source])
    documents = []
    for blob in blobs:
        text = verified_text(repo, scope[0], source, blob)
        text.bind_execution(journal.execution, root["run_id"])
        text.verify()
        documents.append(SimpleNamespace(text=text))
    lookups = []

    def capture(conn, cursor, sql, params, context, many):
        if "SELECT requested.n, i.owner_project_id" in sql:
            lookups.append(sql)

    event.listen(repo.database.engine, "before_cursor_execute", capture)
    try:
        with read_sources(documents):
            for _ in range(5):
                for doc in documents:
                    assert doc.text[:9] == "SYNTHETIC"
        assert len(lookups) == 1
        # The scalar helper owns its own snapshot and returns that check's owner.
        assert authorize_text(repo, journal.execution, root["run_id"], scope[0], source, blobs[0]) == scope[0]
        assert len(lookups) == 2
        with repo.database.transaction() as tx:
            query(
                tx,
                "DELETE FROM project_members WHERE project_id=:p AND actor_id=:a",
                p=scope[0],
                a=repo.actor_id,
            )
        with pytest.raises(AccessDenied):
            authorize_text(repo, journal.execution, root["run_id"], scope[0], source, blobs[0])
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", capture)


def test_mass_read_batches_parent_privacy_in_current_snapshot(repo, scope):
    journal, root, *_ = setup(repo, scope)
    phase = journal.publication(root)
    refs = [phase.record(dict(full=f"SYNTHETIC record {index}")) for index in range(64)]
    phase.commit()
    checks = []

    def capture(conn, cursor, sql, params, context, many):
        if "AS denied" in sql and "FROM execution_entries e" in sql and "execution_entry_denials" in sql:
            checks.append(sql)

    event.listen(repo.database.engine, "before_cursor_execute", capture)
    try:
        with journal.read_operation():
            assert journal.read_many(refs) == [
                dict(full=f"SYNTHETIC record {index}", journal_version="execution-journal/3")
                for index in range(64)
            ]
            journal.authorize_many(refs)
        assert 1 <= len(checks) <= 2
        with repo.database.transaction() as tx:
            query(
                tx,
                "DELETE FROM project_members WHERE project_id=:p AND actor_id=:a",
                p=scope[0],
                a=repo.actor_id,
            )
        with pytest.raises(AccessDenied):
            journal.read_many(refs)
        with pytest.raises(AccessDenied):
            journal.authorize_many(refs)
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", capture)


def test_bound_corpus_uses_prepared_action_scope_and_denies_source_withdrawal(
    repo, scope, producer, monkeypatch
):
    from podgen.domain.contracts.common import BlobRef
    from podgen.runtime.editorial.editorial_inputs import generation_repo, load_editorial_materials
    from podgen.writing.source_tools import SourceCorpus
    from tests.authorization_helpers import withdraw_blob
    from tests.research_material_cases import saved

    reference, _, acquisition, article = saved(repo, scope, producer, monkeypatch)
    materials = load_editorial_materials(generation_repo(repo), scope[0], reference, case_id="hosted-case")
    journal, root, *_ = setup(repo, scope)
    journal.execution.prepare(root["run_id"], generation=[materials.shared_ref])
    corpus = SourceCorpus(materials)
    corpus.bind_execution(journal.execution, root["run_id"])
    representation = repo.get(scope[0], acquisition.sources[0].representation_refs[0]).payload

    def forbidden(*args, **kwargs):
        pytest.fail("prepared corpus reconstructed provenance at a tool boundary")

    with monkeypatch.context() as current:
        current.setattr("podgen.persistence.scope.ScopeAccess.resolve", forbidden)
        current.setattr("podgen.persistence.scope.ScopeAccess.runtime", forbidden)
        result = corpus.execute("read_source", dict(source_id="S11", start=0, end=100), read_id="E1")
        assert result["passage"]["text"] == article[:100]
    withdraw_blob(repo, scope[0], BlobRef.model_validate(representation["canonical_text_blob"]))
    with pytest.raises(AccessDenied):
        corpus.execute("read_source", dict(source_id="S11", start=0, end=100), read_id="E2")


def test_private_evaluation_alias_cannot_satisfy_a_generation_input(repo, scope):
    journal, root, *_ = setup(repo, scope)
    alias = RuntimeRef(record_kind="tool_execution", record_id=root["request_record_id"])
    journal.execution.prepare(root["run_id"], evaluation=[alias])
    with pytest.raises(AccessDenied):
        journal.execution.prepare(root["run_id"], evaluation=[alias], generation=[alias])


def test_two_admitted_documents_cannot_exchange_files(repo, scope):
    journal, root, *_ = setup(repo, scope)
    project, run = scope[0], root["run_id"]
    docs = [RuntimeRef(record_kind="user_input", record_id=uuid4()) for _ in range(2)]
    blobs = save_blobs(repo, project, [(b"first", "text/plain"), (b"second", "text/plain")])
    for doc, blob in zip(docs, blobs, strict=True):
        repo.append_runtime(project, doc, dict(blob=blob.model_dump(mode="json")))
    journal.execution.prepare(run, generation=docs)
    assert authorize_text(repo, journal.execution, run, project, docs[0], blobs[0]) == project
    with pytest.raises(AccessDenied):
        authorize_text(repo, journal.execution, run, project, docs[0], blobs[1])
