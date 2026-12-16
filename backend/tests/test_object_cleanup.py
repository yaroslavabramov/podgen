"""S3 version retirement, including both publication orders and uncertain deletes."""

import io
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from podgen.domain.errors import Conflict, ContractError
from podgen.persistence import object_cleanup
from podgen.persistence.database import query
from podgen.persistence.object_cleanup import sweep_storage
from podgen.persistence.private_journal import writer
from podgen.persistence.private_journal.objects import prepare
from podgen.persistence.repository import Repository
from tests.support.private_journal_core import prepare_private
from tests.support.s3 import versioned_store as versioned_store


def _sweep(repo, *, dry_run=False):
    return sweep_storage(
        repo.database,
        repo.objects,
        older_than_days=2,
        now=datetime.now(UTC) + timedelta(days=3),
        apply_to=None if dry_run else repo.objects.bucket,
    )


def _count(repo, project, table):
    with repo.database.read_transaction() as tx:
        return query(tx, f"SELECT count(*) FROM {table} WHERE project_id=:p", p=project).scalar_one()


def test_sweep_preserves_both_catalogs_unknown_keys_and_history(versioned_store, repo, scope):
    store, project = versioned_store, scope[0]
    actual = Repository(repo.database, store, repo.actor_id, purpose="evaluation")
    blob = actual.save_blob(project, io.BytesIO(b"public"), "text/plain")
    private = prepare(b"private", project)
    writer.commit(actual, project, replace(prepare_private(actual, project), objects={"body": private}))
    store.put(uuid4(), io.BytesIO(b"unknown project"), "text/plain")
    store.client.put_object(Bucket=store.bucket, Key=f"{project}/legacy", Body=b"legacy")
    multi = store.put(project, io.BytesIO(b"history"), "text/plain")
    store.client.put_object(Bucket=store.bucket, Key=multi.storage_key, Body=b"changed")
    orphan = store.put(project, io.BytesIO(b"orphan"), "text/plain")
    with pytest.raises(ContractError, match="storage_bucket_mismatch"):
        sweep_storage(repo.database, store, older_than_days=1, apply_to="wrong")
    assert sweep_storage(repo.database, store, older_than_days=1, apply_to=store.bucket)["eligible"] == 0
    preview = _sweep(actual, dry_run=True)
    assert (
        preview["eligible"] == 1
        and preview["deleted"] == _count(actual, project, "retired_object_versions") == 0
    )
    assert store.read(project, orphan) == b"orphan"
    assert _sweep(actual)["deleted"] == 1
    assert _sweep(actual)["eligible"] == 0
    assert store.read(project, blob) == b"public"
    assert store.read(project, private.reference) == b"private"
    remaining = store.client.list_object_versions(Bucket=store.bucket)
    assert len(remaining["Versions"]) == preview["scanned"]
    assert not remaining.get("DeleteMarkers")
    assert orphan.storage_key not in {item["Key"] for item in remaining["Versions"]}


@pytest.mark.parametrize("private", [False, True])
def test_retirement_wins_before_registration(versioned_store, repo, scope, monkeypatch, private):
    store, project = versioned_store, scope[0]
    actual = Repository(repo.database, store, repo.actor_id, purpose="evaluation")
    value = prepare(b"late writer", project)
    if private:
        command = replace(prepare_private(actual, project), objects={"body": value})
    table = "execution_objects" if private else "blobs"
    before = _count(actual, project, table)
    original = store.publish_version

    def publish(*args):
        result = original(*args)
        assert _sweep(actual)["deleted"] == 1
        return result

    def save():
        if private:
            return writer.commit(actual, project, command)
        return actual.save_blob(project, io.BytesIO(value.body), value.reference.media_type)

    with monkeypatch.context() as patch:
        patch.setattr(store, "publish_version", publish)
        with pytest.raises(Conflict, match="storage_version_retired"):
            save()
    assert _count(actual, project, table) == before
    save()
    assert _count(actual, project, table) == before + 1
    assert store.read(project, value.reference) == value.body
    assert _sweep(actual)["eligible"] == 0


def test_delete_retry_and_winner_during_scan(versioned_store, repo, scope, monkeypatch):
    store, project = versioned_store, scope[0]
    actual = Repository(repo.database, store, repo.actor_id, purpose="evaluation")
    ref = store.put(project, io.BytesIO(b"retry"), "text/plain")

    def uncertain(**kwargs):
        assert kwargs["VersionId"] and kwargs["Key"] == ref.storage_key
        raise TimeoutError()

    with monkeypatch.context() as patch:
        patch.setattr(store.client, "delete_object", uncertain)
        with pytest.raises(TimeoutError):
            _sweep(actual)
    assert _count(actual, project, "retired_object_versions") == 1
    with pytest.raises(Conflict, match="storage_version_retired"):
        actual.save_blob(project, io.BytesIO(b"retry"), "text/plain")
    assert _sweep(actual)["deleted"] == 1
    winner = store.put(project, io.BytesIO(b"winner"), "text/plain")
    original = object_cleanup._retire

    def retire(*args):
        assert actual.save_blob(project, io.BytesIO(b"winner"), "text/plain") == winner
        return original(*args)

    monkeypatch.setattr(object_cleanup, "_retire", retire)
    assert _sweep(actual)["deleted"] == 0
    assert store.read(project, winner) == b"winner"
