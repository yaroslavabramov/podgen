"""A real 0010 journal survives 0011 with a same-run/stage/original-attempt FK."""

from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from podgen.persistence.database import one, query
from tests.support.migrations import migration_database as migration_database


def test_legacy_invocation_upgrade_and_repair_parent_constraint(migration_database, capfd):
    db, migrate = migration_database
    project, actor, record, run, other_run, original, other_review, draft = [uuid4() for _ in range(8)]
    migrate("0010_writing_evaluation")
    with db.transaction() as tx:
        query(tx, "INSERT INTO projects VALUES(:p,'tenant')", p=project)
        query(
            tx,
            "INSERT INTO runtime_records VALUES(:p,:r,'tool_execution','{}'::jsonb,'evaluator')",
            p=project,
            r=record,
        )
        for run_id in (run, other_run):
            query(
                tx,
                "INSERT INTO evaluation_writing_runs(project_id,run_id,actor_id,input_fingerprint,manifest_id,status) VALUES(:p,:r,:a,'legacy-fingerprint',:m,'needs_attention')",
                p=project,
                r=run_id,
                a=actor,
                m=record,
            )
        for invocation, run_id, stage in (
            (original, run, "review"),
            (other_review, other_run, "review"),
            (draft, run, "draft"),
        ):
            query(
                tx,
                "INSERT INTO evaluation_model_invocations(project_id,run_id,invocation_id,stage,status,request_record_id,input_tokens,output_tokens) VALUES(:p,:r,:i,:s,'validation_failed',:q,100,123)",
                p=project,
                r=run_id,
                i=invocation,
                s=stage,
                q=record,
            )
    migrate("0012_own_plan_stages")
    with db.transaction() as tx:
        row = one(tx, "SELECT * FROM evaluation_model_invocations WHERE invocation_id=:i", i=original)
        assert row["attempt_index"] == 0 and row["parent_invocation_id"] is None
        assert row["input_tokens"] == 100 and row["output_tokens"] == 123

    def insert(parent, attempt=1, invocation=None):
        with db.transaction() as tx:
            query(
                tx,
                "INSERT INTO evaluation_model_invocations(project_id,run_id,invocation_id,stage,status,request_record_id,attempt_index,parent_invocation_id) VALUES(:p,:r,:i,'review','prepared',:q,:attempt,:parent)",
                p=project,
                r=run,
                i=invocation or uuid4(),
                q=record,
                attempt=attempt,
                parent=parent,
            )

    for parent in (other_review, draft, uuid4()):
        with pytest.raises(IntegrityError):
            insert(parent)
    repaired = uuid4()
    insert(original, invocation=repaired)
    with pytest.raises(IntegrityError):
        insert(repaired, attempt=2)
    with db.transaction() as tx:
        old = {
            row["invocation_id"]: dict(row)
            for row in query(tx, "SELECT * FROM evaluation_model_invocations").mappings()
        }
    migrate("0060_object_retirement")
    with db.transaction() as tx:
        for row in query(tx, "SELECT * FROM evaluation_model_invocations").mappings():
            assert {key: row[key] for key in old[row["invocation_id"]]} == old[row["invocation_id"]]
            assert row["attempt_kind"] == ("anchor_repair" if row["invocation_id"] == repaired else "role")
        query(
            tx,
            """INSERT INTO evaluation_model_invocations(project_id,run_id,invocation_id,stage,status,request_record_id,
          attempt_index,parent_invocation_id,parent_attempt_index,attempt_kind,operation_kind)
          VALUES(:p,:r,:i,'review','prepared',:q,2,:parent,1,'credit_retry','anchor_repair')""",
            p=project,
            r=run,
            i=uuid4(),
            q=record,
            parent=repaired,
        )

    from subprocess import CalledProcessError

    with pytest.raises(CalledProcessError):
        migrate("head")
    assert "Pre-release model history present" in capfd.readouterr().err
    with db.read_transaction() as tx:
        assert query(tx, "SELECT count(*) FROM evaluation_model_invocations").scalar_one() == len(old) + 1


def test_single_journal_has_no_previous_storage_or_trigger_fallback(database):
    with database.read_transaction() as tx:
        for table in (
            "evaluation_model_invocations",
            "evaluation_model_turns",
            "evaluation_invocation_events",
            "execution_tool_results",
            "execution_provider_calls",
        ):
            assert query(tx, "SELECT to_regclass(:name)", name=table).scalar_one() is None
        assert not query(
            tx,
            """SELECT 1 FROM information_schema.columns
            WHERE table_schema='public' AND table_name='evaluation_writing_runs'
              AND column_name='execution_storage'""",
        ).first()
        assert not query(
            tx,
            """SELECT 1 FROM pg_proc WHERE pronamespace='public'::regnamespace
            AND prosrc ~ 'evaluation_(invocation_events|model_turns|model_invocations)'""",
        ).first()
