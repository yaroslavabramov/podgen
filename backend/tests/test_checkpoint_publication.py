"""Real storage, concurrent writers and failures across a private checkpoint boundary."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from uuid import uuid4, uuid5

import pytest
from sqlalchemy import event

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict
from podgen.persistence.database import query
from podgen.persistence.private_journal import store as writer
from podgen.persistence.private_journal.contracts import SemanticResult
from podgen.persistence.private_journal.objects import prepare
from podgen.runtime.editorial.journal import WritingJournal
from tests.support.private_journal_core import private as private


def _receipt(command, project):
    obj = prepare(b'{"usage":41}', project)
    alias = dict(
        record_id=str(uuid5(command.entry_id, "receipt")),
        record_kind="tool_execution",
        payload=dict(blob=obj.reference.model_dump(mode="json")),
    )
    return replace(command, objects=(obj,), views=(alias,))


def _state(repo, project):
    with repo.database.read_transaction() as tx:
        return tuple(
            query(tx, f"SELECT count(*) FROM {table} WHERE project_id=:p", p=project).scalar_one()
            for table in ("execution_entries", "execution_objects", "execution_attempt_states")
        )


def test_second_dispatch_rejected_even_with_a_new_archive_id(private):
    repo, project, step = private
    writer.save(WritingJournal(repo, project), step)
    intent = replace(
        step, kind="submit_intent", entry_id=uuid4(), attempt=None, state=dict(status="submitting")
    )
    writer.save(WritingJournal(repo, project), intent)
    with pytest.raises(Conflict, match="writing_step_already_saved"):
        writer.save(WritingJournal(repo, project), replace(intent, entry_id=uuid4()))
    assert _state(repo, project) == (2, 0, 1)


def test_two_deliveries_publish_one_checkpoint_and_one_owner(private):
    repo, project, command = private
    command = _receipt(command, project)
    start = Barrier(2, timeout=20)

    def deliver(_):
        start.wait()
        try:
            writer.save(WritingJournal(repo, project), command)
            return True
        except Conflict as error:
            assert error.code == "writing_step_already_saved"
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(deliver, range(2))) == [False, True]
    assert _state(repo, project) == (1, 1, 1)


def test_sql_retry_keeps_one_copy_of_the_wire_bytes(private):
    repo, project, command = private
    command = _receipt(command, project)
    writes = []

    def race(conn, cursor, statement, parameters, context, many):
        if "INSERT INTO execution_attempt_states " in statement:
            writes.append(1)
            if len(writes) == 1:
                cursor.execute("DO $$ BEGIN RAISE serialization_failure; END $$")

    event.listen(repo.database.engine, "before_cursor_execute", race)
    try:
        writer.save(WritingJournal(repo, project), command)
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", race)
    assert len(writes) == 2
    assert _state(repo, project) == (1, 1, 1)


def test_interruption_after_sql_append_rolls_back_bytes_and_checkpoint(private, monkeypatch):
    repo, project, command = private
    first, second = prepare(b"first", project), prepare(b"second", project)
    command = replace(command, objects=(first, second))
    append = writer.transaction_scope.verify

    def interrupt(*args):
        append(*args)
        raise RuntimeError("interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(writer.transaction_scope, "verify", interrupt)
        with pytest.raises(RuntimeError, match="interrupted"):
            writer.save(WritingJournal(repo, project), command)
    assert _state(repo, project) == (0, 0, 0)
    writer.save(WritingJournal(repo, project), command)
    assert _state(repo, project) == (1, 2, 1)


def test_result_is_published_once_and_keeps_its_citations(private):
    repo, project, command = private
    journal = WritingJournal(repo, project)
    command = _receipt(command, project)
    writer.save(journal, command)
    cited = RuntimeRef(record_id=command.views[0]["record_id"], record_kind="tool_execution")
    output = RuntimeRef(record_id=uuid4(), record_kind="tool_execution")
    payload = dict(
        contract="writing-output/1",
        stage="draft",
        request_ref=cited.model_dump(mode="json"),
        output="spoken text",
    )
    final = replace(
        command,
        kind="attempt_output",
        entry_id=uuid4(),
        attempt=None,
        objects=(),
        views=(),
        state=dict(status="completed", output_record_id=str(output.record_id)),
        semantic_result=SemanticResult(output, payload),
    )
    writer.save(journal, final)
    assert journal.read(output) == payload
    before = _state(repo, project)
    for text in ("spoken text", "another text"):
        repeated = replace(
            final, entry_id=uuid4(), semantic_result=SemanticResult(output, dict(payload, output=text))
        )
        with pytest.raises(Conflict, match="runtime_id_reused_with_different_input"):
            writer.save(journal, repeated)
    assert _state(repo, project) == before
    assert journal.read(output) == payload
