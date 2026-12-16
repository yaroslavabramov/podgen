"""Real storage, concurrent writers and failures across a private checkpoint boundary."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import event

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied, Conflict
from podgen.persistence.database import query
from podgen.persistence.dependencies import DependencyLedger
from podgen.persistence.private_journal import writer
from podgen.persistence.private_journal.objects import prepare
from tests.factories import Factory
from tests.support.private_journal_core import private as private


def _receipt(command, project):
    obj = prepare(b'{"usage":41}', project)
    alias = dict(
        record_id=str(command.archive_id("receipt")),
        record_kind="tool_execution",
        payload=dict(blob=obj.reference.model_dump(mode="json")),
    )
    return replace(command, objects={"raw": obj}, views=(alias,))


def _state(repo, project):
    with repo.database.read_transaction() as tx:
        return tuple(
            query(tx, f"SELECT count(*) FROM {table} WHERE project_id=:p", p=project).scalar_one()
            for table in ("execution_entries", "execution_objects", "execution_heads")
        )


def test_private_receipt_uses_one_preflight_and_one_atomic_publication(private):
    repo, project, command = private
    commands = []

    def observe(conn, cursor, statement, parameters, context, many):
        assert not many
        commands.append(statement)

    event.listen(repo.database.engine, "before_cursor_execute", observe)
    try:
        result = writer.commit(repo, project, _receipt(command, project))
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", observe)
    assert result["created"] and _state(repo, project) == (1, 1, 1)
    assert len(commands) == 2
    assert "INSERT INTO" not in commands[0]
    assert all(
        "INSERT INTO " + name in commands[1]
        for name in ("execution_heads", "execution_entries", "execution_objects")
    )


def test_two_deliveries_publish_one_checkpoint_and_one_owner(private, monkeypatch):
    repo, project, command = private
    command = _receipt(command, project)
    uploaded = Barrier(2, timeout=20)
    upload = writer.upload

    def together(*args):
        upload(*args)
        uploaded.wait()

    monkeypatch.setattr(writer, "upload", together)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: writer.commit(repo, project, command), range(2)))
    assert sorted(row["created"] for row in results) == [False, True]
    assert {row["entry_id"] for row in results} == {command.entry_id}
    assert _state(repo, project) == (1, 1, 1)
    assert not writer.commit(repo, project, command)["created"]


def test_sql_retry_never_repeats_object_upload(private, monkeypatch):
    repo, project, command = private
    command = _receipt(command, project)
    upload = writer.upload
    uploads, writes = [], []

    def count_uploads(*args):
        uploads.append(1)
        upload(*args)

    def race(conn, cursor, statement, parameters, context, many):
        if "INSERT INTO execution_heads " in statement:
            writes.append(1)
            if len(writes) == 1:
                cursor.execute("DO $$ BEGIN RAISE serialization_failure; END $$")

    monkeypatch.setattr(writer, "upload", count_uploads)
    event.listen(repo.database.engine, "before_cursor_execute", race)
    try:
        assert writer.commit(repo, project, command)["created"]
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", race)
    assert len(uploads) == 1 and len(writes) == 2
    assert _state(repo, project) == (1, 1, 1)


def test_interrupted_second_object_cannot_advance_checkpoint(private, monkeypatch):
    repo, project, command = private
    first, second = prepare(b"first", project), prepare(b"second", project)
    command = replace(command, objects={"first": first, "second": second})
    publish = repo.objects.publish

    def interrupt(project, staged):
        if staged.reference(project) == second.reference:
            raise OSError("interrupted")
        return publish(project, staged)

    with monkeypatch.context() as patch:
        patch.setattr(repo.objects, "publish", interrupt)
        with pytest.raises(OSError, match="interrupted"):
            writer.commit(repo, project, command)
    assert _state(repo, project) == (0, 0, 0)
    assert writer.commit(repo, project, command)["created"]
    assert _state(repo, project) == (1, 2, 1)


@pytest.mark.parametrize("withdraw", ["entry", "hash"])
def test_parent_denial_during_upload_prevents_publication(private, scope, producer, monkeypatch, withdraw):
    repo, project, command = private
    parent = _receipt(command, project)
    writer.commit(repo, project, parent)
    upload = writer.upload

    policy = Factory(repo, *scope, producer).make("Policy", dict(policy_kind="audio", rules={}))
    reason = DependencyLedger(repo).invalidate(
        project, policy.ref, reason="test revocation", category="quality"
    )

    def withdraw_after(*args):
        upload(*args)
        with repo.database.transaction() as tx:
            if withdraw == "entry":
                query(
                    tx,
                    "INSERT INTO execution_entry_denials VALUES(:p,:e,:event,'revoked')",
                    p=project,
                    e=parent.entry_id,
                    event=reason,
                )
            else:
                query(
                    tx,
                    "INSERT INTO blob_access_revocations(project_id,sha256,event_id,reason)"
                    " VALUES(:p,:h,:event,'revoked')",
                    p=project,
                    h=parent.objects["raw"].reference.sha256,
                    event=reason,
                )

    monkeypatch.setattr(writer, "upload", withdraw_after)
    child = replace(
        command,
        kind="observation",
        operation_id=uuid4(),
        expected_revision=1,
        parents=(parent.entry_id,),
        objects={"new": prepare(b"next", project)},
    )
    with pytest.raises(AccessDenied):
        writer.commit(repo, project, child)
    assert _state(repo, project) == (1, 1, 1)


def test_archive_alias_cannot_shadow_a_runtime_record(private):
    repo, project, command = private
    command = _receipt(command, project)
    alias = RuntimeRef(record_id=command.archive_id("receipt"), record_kind="tool_execution")
    repo.append_runtime(project, alias, {"already": "present"})
    with pytest.raises(Conflict, match="private_archive_reference_already_owned"):
        writer.commit(repo, project, command)
    assert _state(repo, project) == (0, 0, 0)
