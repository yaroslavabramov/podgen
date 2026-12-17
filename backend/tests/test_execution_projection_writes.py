"""Direct role and turn updates."""

from uuid import uuid4

from podgen.persistence.database import one, query
from podgen.persistence.execution.inputs import bind
from podgen.runtime.editorial.journal import WritingJournal
from tests.support.private_journal_core import private as private


def _keys(project, command):
    return dict(p=project, r=command.run_id, a=command.attempt_id, s=uuid4(), inputs=command.input_set_id)


def _append(tx, keys, revision, *, root=False, **data):
    from podgen.persistence.private_journal.contracts import Step
    from podgen.persistence.private_journal.steps import changes

    step = Step(
        keys["r"],
        keys["a"],
        keys["inputs"],
        "observation",
        **data,
        step_id=None if root else keys["s"],
        step_index=None if root else 0,
    )
    query(
        tx,
        """INSERT INTO execution_entries(project_id,run_id,entry_id,revision,checkpoint_kind,
        operation_id,attempt_id,step_id,step_index,input_set_id)
        VALUES(:p,:r,:id,:revision,'observation',:op,:a,:step,:idx,:inputs)""",
        **keys,
        id=step.entry_id,
        revision=revision,
        op=step.operation_id,
        step=step.step_id,
        idx=step.step_index,
    )
    for statement in changes(keys["p"], step, revision):
        tx.execute(statement)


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
    extra = WritingJournal(repo, project).record(dict(extra=True), kind="user_input")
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
            """SELECT DISTINCT input_set_id FROM execution_entries
            WHERE project_id=:p AND run_id=:r AND attempt_id=:a AND step_id=:s""",
            **keys,
        ).scalars()
        assert set(sets) == {keys["inputs"], later["set_id"]}


def test_late_turn_update_cannot_reset_completed_role(private):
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
        assert query(tx, "SELECT to_regprocedure('maintain_execution_state()')").scalar_one() is None
