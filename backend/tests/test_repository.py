from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy.exc import DBAPIError, IntegrityError

from podgen.domain.contracts.common import ArtifactRef
from podgen.domain.errors import AccessDenied, Conflict
from podgen.persistence.database import query
from tests.factories import Factory


@pytest.fixture
def factory(repo, scope, producer):
    return Factory(repo, *scope, producer).setup()


def policy(text):
    return dict(policy_kind="data", rules={"text": text})


def test_long_unicode_payload_round_trips_exactly(factory):
    f = factory
    text = ("Тест 🛰️ е\u0301 𐀀\0\n" * 25000) + "\nПОСЛЕДНИЙ АБЗАЦ: ничего не потеряно."
    saved = f.make("Policy", policy(text))
    loaded = f.repo.get(f.project, saved.ref)
    assert loaded.payload["rules"]["text"] == text
    assert loaded.content_hash == saved.content_hash


def test_immutable_history_and_scoped_database_foreign_keys(factory):
    f = factory
    old = f.make("Policy", policy("Первый полный текст"))
    new = f.make("Policy", policy("Исправленный полный текст"), artifact_id=old.ref.artifact_id)
    assert old.ref.artifact_id == new.ref.artifact_id
    assert old.ref.revision_id != new.ref.revision_id
    assert f.repo.get(f.project, old.ref).payload["rules"]["text"] == "Первый полный текст"
    with pytest.raises(DBAPIError, match="immutable_history"):
        with f.repo.database.transaction() as tx:
            query(tx, "DELETE FROM artifact_revisions WHERE revision_id=:id", id=old.ref.revision_id)
    foreign = uuid4()
    with f.repo.database.transaction() as tx:
        query(tx, "INSERT INTO projects(project_id,namespace_kind) VALUES(:p,'tenant')", p=foreign)
    with pytest.raises(IntegrityError):
        with f.repo.database.transaction() as tx:
            query(
                tx,
                "INSERT INTO revision_links VALUES(:p,:c,:i)",
                p=foreign,
                c=old.ref.revision_id,
                i=new.ref.revision_id,
            )


def test_idempotency_same_operation_and_concurrent_retry(factory):
    f = factory
    payload = policy("Один текст")
    operation = uuid4()

    def save():
        return f.repo.create(f.project, "Policy", payload, producer=f.producer, operation_id=operation)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = list(pool.map(lambda _: save(), range(2)))
    assert first.ref == second.ref
    with pytest.raises(Conflict, match="operation_id_reused"):
        f.repo.create(f.project, "Policy", policy("Другое"), producer=f.producer, operation_id=operation)


def test_foreign_refs_forged_kind_and_live_acl(factory):
    f = factory
    saved = f.make("Policy", policy("Секрет проекта"))
    other = uuid4()
    with f.repo.database.transaction() as tx:
        query(tx, "INSERT INTO projects(project_id,namespace_kind) VALUES(:p,'tenant')", p=other)
        query(tx, "INSERT INTO project_members VALUES(:p,:a,'owner')", p=other, a=f.repo.actor_id)
    for ref in [
        saved.ref,
        saved.ref.model_copy(update={"kind": "ModelProfile"}),
        ArtifactRef(artifact_id=uuid4(), revision_id=uuid4(), kind="Policy"),
    ]:
        with pytest.raises(AccessDenied, match="reference_unavailable"):
            f.repo.get(other, ref)
    with pytest.raises(AccessDenied):
        f.repo.create(
            other, "Policy", saved.payload, producer=f.producer, operation_id=uuid4(), input_refs=[saved.ref]
        )
    with f.repo.database.transaction() as tx:
        query(
            tx,
            "DELETE FROM project_members WHERE project_id=:p AND actor_id=:a",
            p=f.project,
            a=f.repo.actor_id,
        )
    with pytest.raises(AccessDenied):
        f.repo.get(f.project, saved.ref)


def test_invalid_fields_kinds_and_unsafe_json(factory):
    f = factory
    payload = policy("Текст")
    for bad in [payload | {"unknown": "field"}, {"rules": {}}, payload | {"policy_kind": "nonsense"}]:
        with pytest.raises((ValueError, ValidationError)):
            f.make("Policy", bad)
    with pytest.raises(ValueError, match="unsupported_kind"):
        f.make("UnknownArtifact", {})
    for value in [float("nan"), float("inf"), 2**60, "\ud800"]:
        with pytest.raises((ValueError, UnicodeError)):
            f.make("Policy", dict(policy_kind="data", rules={"bad": value}))
