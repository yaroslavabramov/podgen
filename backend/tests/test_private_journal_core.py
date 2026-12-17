"""Atomic private storage boundaries against real PostgreSQL and local object storage."""

from dataclasses import replace
from uuid import uuid4, uuid5

import pytest

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.persistence.database import one, query
from podgen.persistence.private_journal.archive import ExecutionArchiveAdapter
from podgen.persistence.private_journal.objects import prepare
from podgen.persistence.private_journal.store import save
from podgen.runtime.editorial.journal import WritingJournal
from tests.support.private_journal_core import private as private


def test_checkpoint_retry_is_exact_and_has_no_generic_projection(private):
    repo, project, command = private
    tables = (
        "runtime_records",
        "runtime_runtime_refs",
        "runtime_blob_refs",
        "evaluator_blob_classifications",
    )

    def counts():
        with repo.database.read_transaction() as tx:
            return {
                table: query(tx, f"SELECT count(*) FROM {table} WHERE project_id=:p", p=project).scalar_one()
                for table in tables
            }

    before = counts()
    save(WritingJournal(repo, project), command)
    for repeat in (
        command,
        replace(command, attempt=dict(command.attempt, stage="other")),
        replace(command, entry_id=uuid4()),
    ):
        with pytest.raises(Conflict, match="writing_step_already_saved"):
            save(WritingJournal(repo, project), repeat)
    assert counts() == before


def test_archive_full_payload_and_owned_bytes_are_private(private):
    repo, project, command = private
    obj = prepare(b'{"source":"SYNTHETIC complete receipt"}', project)
    ref = RuntimeRef(record_kind="tool_execution", record_id=uuid5(command.entry_id, "receipt"))
    payload = dict(
        contract="synthetic-private/3",
        full="NUL\x00retained",
        value=2**63 - 1,
        body=obj.reference.model_dump(mode="json"),
    )
    command = replace(
        command,
        objects=dict(raw=obj),
        views=(dict(record_id=str(ref.record_id), record_kind=ref.record_kind, payload=payload),),
    )
    save(WritingJournal(repo, project), command)
    adapter = ExecutionArchiveAdapter(repo, project)
    assert adapter.read(ref) == payload
    assert adapter.read_blob(ref, obj.reference) == obj.body
    with pytest.raises(AccessDenied):
        repo.get_runtime(project, ref)
    with repo.database.read_transaction() as tx:
        assert (
            query(
                tx,
                "SELECT count(*) FROM blobs WHERE project_id=:p AND storage_key=:key",
                p=project,
                key=obj.reference.storage_key,
            ).scalar_one()
            == 0
        )


@pytest.mark.parametrize(
    ("mutation", "error", "reason"),
    [
        ("DELETE FROM writing_bindings", ContractError, "unbound_private_checkpoint_source"),
        (
            "UPDATE writing_bindings SET binding='{}'::jsonb",
            ContractError,
            "unbound_private_checkpoint_source",
        ),
    ],
)
def test_source_binding_is_checked_at_commit(private, mutation, error, reason):

    repo, project, command = private
    with repo.database.read_transaction() as tx:
        source = one(
            tx,
            """SELECT binding FROM execution_input_resources
            WHERE project_id=:p AND set_id=:s AND resource_kind='runtime'""",
            p=project,
            s=command.input_set_id,
        )["binding"]
    obj = prepare(b"synthetic local content", project)
    view = dict(
        record_id=str(uuid5(command.entry_id, "request")),
        record_kind="tool_execution",
        payload=dict(source=source, body=obj.reference.model_dump(mode="json")),
    )
    command = replace(command, views=(view,), objects=dict(raw=obj))
    with repo.database.transaction() as tx:
        result = query(
            tx,
            f"""{mutation}
            WHERE project_id=:p AND run_id=:r AND resource_kind='runtime' AND identity=:i""",
            p=project,
            r=command.run_id,
            i=source["record_id"],
        )
        assert result.rowcount == 1
    with pytest.raises(error, match=reason):
        save(WritingJournal(repo, project), command)
    with repo.database.read_transaction() as tx:
        assert not one(
            tx,
            "SELECT 1 FROM execution_entries WHERE project_id=:p AND run_id=:r",
            p=project,
            r=command.run_id,
        )


def test_checkpoint_validates_all_pages_of_external_sources(private, monkeypatch):
    from podgen.persistence.execution.inputs import bind
    from podgen.persistence.private_journal import bindings
    from podgen.runtime.editorial.journal import WritingJournal

    repo, project, command = private
    monkeypatch.setattr(bindings, "PAGE", 1)
    journal = WritingJournal(repo, project)
    refs = [journal.record(dict(number=n), kind="user_input").model_dump(mode="json") for n in range(3)]
    bound = bind(repo, project, command.run_id, [dict(purpose="evaluation", ref=r) for r in refs[:2]])

    def checkpoint(sources):
        view = dict(
            record_id=str(uuid5(command.entry_id, "request")),
            record_kind="tool_execution",
            payload=dict(sources=sources),
        )
        return replace(command, views=(view,), input_set_id=bound["set_id"])

    with pytest.raises(ContractError, match="unbound_private_checkpoint_source"):
        save(WritingJournal(repo, project), checkpoint(refs))
    save(WritingJournal(repo, project), checkpoint(refs[:2]))
