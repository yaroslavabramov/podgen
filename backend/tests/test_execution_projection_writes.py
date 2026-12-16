"""Real entry triggers, including migration across a partially completed turn."""

from uuid import uuid4

from podgen.persistence.database import json_text, one, query
from podgen.persistence.execution.inputs import bind
from podgen.persistence.objects import FileObjectStore
from podgen.persistence.repository import Repository
from podgen.runtime.evaluation.journal import EvaluationJournal
from tests.support.migrations import migration_database as migration_database
from tests.support.private_journal_core import prepare_private
from tests.support.private_journal_core import private as private


def _keys(project, command):
    return dict(p=project, r=command.run_id, a=command.attempt_id, s=uuid4(), inputs=command.input_set_id)


def _append(tx, keys, revision, *, root=False, **data):
    query(
        tx,
        """INSERT INTO execution_entries
        (project_id,run_id,entry_id,revision,commit_key,content_hash,checkpoint_kind,
         operation_id,attempt_id,step_id,step_index,input_set_id,data)
        VALUES(:p,:r,:entry,:revision,:key,'synthetic','observation',
               :op,:a,:step,:idx,:inputs,CAST(:data AS json))""",
        **keys,
        entry=uuid4(),
        revision=revision,
        key=str(uuid4()),
        op=uuid4(),
        step=None if root else keys["s"],
        idx=None if root else 0,
        data=json_text(data),
    )


def _state(tx, keys):
    return one(
        tx,
        """SELECT a.descriptor AS attempt, s.descriptor AS step,
                  a.revision AS attempt_revision, s.revision AS step_revision,
                  a.ctid::text AS attempt_row, s.ctid::text AS step_row
           FROM execution_attempt_states a
           JOIN execution_step_states s USING(project_id,run_id,attempt_id)
           WHERE a.project_id=:p AND a.run_id=:r AND a.attempt_id=:a AND s.step_id=:s""",
        **keys,
    )


def test_unchanged_descriptors_keep_the_same_tuples_and_all_input_generations(private):
    repo, project, command = private
    keys = _keys(project, command)
    extra = EvaluationJournal(repo, project).record(dict(extra=True), kind="user_input")
    later = bind(
        repo, project, command.run_id, [dict(purpose="evaluation", ref=extra.model_dump(mode="json"))]
    )
    with repo.database.transaction() as tx:
        _append(tx, keys, 1, root=True, attempt=dict(stage="draft", status="prepared"))
        # A pooled backend can still have unflushed updates from a prior transaction.
        step_updates = "SELECT pg_stat_get_xact_tuples_updated('execution_step_states'::regclass)"
        before = query(tx, step_updates).scalar_one()
        _append(
            tx, keys, 2, physical=dict(status="prepared"), state=dict(status="submitting", input_tokens=8)
        )
        submitted = _state(tx, keys)
        assert submitted["attempt"]["status"] == "tool_running"
        assert submitted["step"] == dict(status="submitting", input_tokens=8)
        assert query(tx, step_updates).scalar_one() == before
        _append(tx, keys, 3, state=dict(status="response_completed", output_tokens=12))
        received = _state(tx, keys)
        assert received["attempt_row"] == submitted["attempt_row"]
        assert received["step_row"] != submitted["step_row"]
        assert received["step"] == dict(status="response_completed", input_tokens=8, output_tokens=12)
        _append(tx, keys, 4, state=dict(status="response_completed"))
        _append(tx, dict(keys, inputs=later["set_id"]), 5)
        assert _state(tx, keys) == received
        sets = query(
            tx,
            """SELECT input_set_id FROM execution_state_inputs
            WHERE project_id=:p AND run_id=:r AND attempt_id=:a AND step_id=:s""",
            **keys,
        ).scalars()
        assert set(sets) == {keys["inputs"], later["set_id"]}


def test_stale_replay_cannot_reset_completed_attempt_or_its_step(private):
    repo, project, command = private
    keys = _keys(project, command)
    with repo.database.transaction() as tx:
        _append(tx, keys, 1, root=True, attempt=dict(stage="draft", status="prepared"))
        _append(tx, keys, 2, physical=dict(status="prepared"))
        _append(tx, keys, 3, state=dict(status="response_completed"))
        _append(tx, keys, 4, root=True, state=dict(status="completed"))
        _append(tx, keys, 5, state=dict(status="outcome_unknown"))
        final = _state(tx, keys)
        assert final["attempt"]["status"] == "completed"
        assert final["step"]["status"] == "outcome_unknown"
        assert (final["attempt_revision"], final["step_revision"]) == (4, 5)
        query(
            tx,
            """SELECT project_execution_state(project_id,run_id,attempt_id,step_id,
                   step_index,input_set_id,revision,data)
               FROM execution_entries WHERE project_id=:p AND run_id=:r AND revision<=3""",
            **keys,
        ).all()
        assert _state(tx, keys) == final


def test_projection_upgrade_and_rollback_preserve_in_flight_turn(migration_database, tmp_path):
    db, migrate = migration_database
    # The current binder uses series. Restore the pre-0055 input layout
    # before creating the in-flight 0054 journal entries.
    migrate("0056_execution_input_series")
    project, actor = uuid4(), uuid4()
    with db.transaction() as tx:
        query(tx, "INSERT INTO projects(project_id,namespace_kind) VALUES(:p,'tenant')", p=project)
        query(tx, "INSERT INTO project_members VALUES(:p,:a,'owner')", p=project, a=actor)
    repo = Repository(db, FileObjectStore(tmp_path / "objects"), actor, purpose="evaluation")
    keys = _keys(project, prepare_private(repo, project))
    migrate("0054_repair_batches", downgrade=True)
    with db.transaction() as tx:
        _append(tx, keys, 1, root=True, attempt=dict(stage="draft", status="prepared"))
        _append(tx, keys, 2, physical=dict(status="submitting", input_tokens=8))
        before = _state(tx, keys)
    migrate("0055_execution_state_changes")
    with db.transaction() as tx:
        assert _state(tx, keys) == before
        _append(tx, keys, 3, state=dict(status="response_completed", output_tokens=12))
        received = _state(tx, keys)
        assert received["step"] == dict(status="response_completed", input_tokens=8, output_tokens=12)
    migrate("0054_repair_batches", downgrade=True)
    with db.transaction() as tx:
        assert _state(tx, keys) == received
        _append(tx, keys, 4, root=True, state=dict(status="completed"))
        completed = _state(tx, keys)
        assert completed["attempt"]["status"] == "completed"
    migrate("0055_execution_state_changes")
    with db.transaction() as tx:
        assert _state(tx, keys) == completed
        assert (
            query(
                tx, "SELECT count(*) FROM execution_entries WHERE project_id=:p AND run_id=:r", **keys
            ).scalar_one()
            == 4
        )
    migrate("head")
    with db.transaction() as tx:
        assert _state(tx, keys) == completed
        assert query(tx, "SELECT to_regprocedure('bind_evaluation_event_turn()')").scalar_one() is None
        _append(tx, keys, 5, root=True, state=dict(output_tokens=13))
        assert _state(tx, keys)["attempt"] == dict(completed["attempt"], output_tokens=13)
