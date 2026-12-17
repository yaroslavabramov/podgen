"""Upgrade a real multi-record step, independently of the current application writer."""

from uuid import uuid4

import pytest

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.persistence.database import json_text, query
from podgen.persistence.objects import FileObjectStore
from podgen.persistence.private_journal.objects import prepare
from podgen.persistence.repository import Repository
from podgen.runtime.editorial.journal import WritingJournal
from tests.support.migrations import migration_database as migration_database


def test_step_records_survive_upgrade_with_exact_bodies_and_independent_files(migration_database, tmp_path):
    db, migrate = migration_database
    migrate("0071_run_inputs")
    project, actor = uuid4(), uuid4()
    params = dict(p=project, actor=actor, run=uuid4(), manifest=uuid4(), entry=uuid4(), inputs=uuid4())
    withdrawn = RuntimeRef(record_kind="tool_execution", record_id=uuid4())
    saved = RuntimeRef(record_kind="tool_execution", record_id=uuid4())
    refs = [RuntimeRef(record_kind="tool_execution", record_id=uuid4()) for _ in range(2)]
    views = [ref.model_dump(mode="json") for ref in refs]
    views[1]["event"] = dict(kind="reply", source_turn_index=7)
    obj = prepare(b"\x00\xffpayload", project)
    payloads = [
        dict(text="exact\x00value", number=2**63 - 1),
        dict(event_kind="reply", body=obj.reference.model_dump(mode="json")),
    ]
    with db.transaction() as tx:
        query(tx, "INSERT INTO projects(project_id,namespace_kind) VALUES(:p,'tenant')", **params)
        query(tx, "INSERT INTO project_members VALUES(:p,:actor,'owner')", **params)
        query(
            tx,
            "INSERT INTO runtime_records VALUES(:p,:manifest,'context_assembly','{}','evaluator')",
            **params,
        )
        query(
            tx,
            """INSERT INTO evaluation_writing_runs(project_id,run_id,actor_id,input_fingerprint,manifest_id,status)
                    VALUES(:p,:run,:actor,'test',:manifest,'prepared')""",
            **params,
        )
        query(
            tx,
            """INSERT INTO execution_input_sets(project_id,run_id,set_id,generation,identity,roots)
                    VALUES(:p,:run,:inputs,0,'input','[{}]')""",
            **params,
        )
        query(
            tx,
            """INSERT INTO writing_bindings(project_id,run_id,generation,owner_project_id,resource_kind,identity,binding)
             VALUES(:p,:run,0,:p,'runtime',CAST(:manifest AS text),jsonb_build_object('record_id',CAST(:manifest AS text),'record_kind','context_assembly'))""",
            **params,
        )
        query(
            tx,
            """INSERT INTO execution_entries(project_id,run_id,entry_id,revision,checkpoint_kind,operation_id,
            attempt_id,input_set_id,archive_views,archive_payloads,archive_ids,owned_objects)
            VALUES(:p,:run,:entry,1,'observation',:op,:attempt,:inputs,
            CAST(:views AS jsonb),CAST(:payloads AS json),:ids,CAST(:owned AS jsonb))""",
            **params,
            op=uuid4(),
            attempt=uuid4(),
            views=json_text(views),
            payloads=json_text(payloads),
            ids=[ref.record_id for ref in refs],
            owned=json_text(dict(body=obj.reference.model_dump(mode="json"))),
        )
        query(
            tx,
            """INSERT INTO execution_objects(project_id,sha256,media_type,byte_length,storage_key,first_entry_id,body)
                VALUES(:p,:sha256,:media_type,:byte_length,:storage_key,:entry,:body)""",
            **params,
            **obj.reference.model_dump(),
            body=obj.body,
        )
        for source in (saved, withdrawn):
            query(
                tx,
                """INSERT INTO runtime_records(project_id,record_id,record_kind,payload,audience,
                            execution_run_id,execution_input_set_id)
                   VALUES(:p,:record,'tool_execution',CAST(:payload AS jsonb),'evaluator',:run,:inputs)""",
                **params,
                record=source.record_id,
                payload=json_text(dict(saved=True)),
            )
        query(
            tx,
            "INSERT INTO execution_record_withdrawals VALUES(:p,:record,:event,'withdrawn')",
            **params,
            record=withdrawn.record_id,
            event=uuid4(),
        )
    migrate("head")
    repo = Repository(db, FileObjectStore(tmp_path / "store"), actor, purpose="evaluation")
    journal = WritingJournal(repo, project)
    assert journal.read_many(refs) == payloads
    assert journal.read_blob(refs[1], obj.reference) == obj.body
    with pytest.raises(AccessDenied):
        journal.read_blob(refs[0], obj.reference)
    assert repo.get_runtime(project, saved) == dict(saved=True)
    with pytest.raises(AccessDenied):
        repo.get_runtime(project, withdrawn)
