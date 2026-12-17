"""Stage-addressed cold state preserves lineage, usage and fresh selected privacy."""

from uuid import UUID, uuid4, uuid5

import pytest

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.persistence.batch_insert import insert_rows
from podgen.persistence.database import json_text, query
from podgen.persistence.dependencies import DependencyLedger
from podgen.persistence.execution.inputs import bind
from podgen.persistence.private_journal import current_state as attempt_projection
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.editorial.usage import attempt_usage
from tests.support.private_journal_privacy import private_scope as private_scope


def _header(case, stage, index=0, parent=None):
    return dict(
        project_id=case.project,
        run_id=case.run_id,
        invocation_id=uuid4(),
        stage=stage,
        status="prepared",
        request_record_id=case.request.record_id,
        attempt_index=index,
        parent_invocation_id=parent,
        parent_attempt_index=0 if parent else None,
        attempt_kind="input_budget_retry" if parent else "role",
        operation_kind="role",
        provider_response_id=None,
        input_tokens=None,
        output_tokens=None,
        output_record_id=None,
    )


def _fact(case, attempt, data, *, step=None, bound=None):
    case.revision += 1
    return dict(
        project_id=case.project,
        run_id=case.run_id,
        entry_id=uuid4(),
        revision=case.revision,
        checkpoint_kind="observation",
        operation_id=uuid4(),
        attempt_id=attempt,
        step_index=step,
        step_id=uuid5(attempt, f"step:{step}") if step is not None else None,
        input_set_id=(bound or case.bound)["set_id"],
        archive_views=json_text([dict(record_id=str(uuid4()), record_kind="tool_execution")]),
        archive_payloads=json_text([data]),
    )


def _wire(row):
    return {key: str(value) if isinstance(value, UUID) else value for key, value in row.items()}


@pytest.fixture
def attempts_case(private_scope):
    case = private_scope
    case.request = RuntimeRef(record_kind="tool_execution", record_id=uuid4())
    case.repo.append_runtime(case.project, case.request, dict(synthetic=True), audience="evaluator")
    old = _header(case, "draft")
    old.update(status="validation_failed", input_tokens=7)
    selected = _header(case, "draft", 1, old["invocation_id"])
    irrelevant = _header(case, "review")
    late_source = case.repo.create(
        case.project,
        "Policy",
        dict(policy_kind="data", rules=dict(late="source")),
        producer=case.producer,
        operation_id=uuid4(),
    )
    late = bind(
        case.repo,
        case.project,
        case.run_id,
        [dict(purpose="evaluation", ref=late_source.ref.model_dump(mode="json"))],
    )
    rows = [
        _fact(case, selected["invocation_id"], dict(attempt=_wire(selected))),
        _fact(case, irrelevant["invocation_id"], dict(attempt=_wire(irrelevant)), bound=late),
        _fact(case, old["invocation_id"], dict(attempt=_wire(old), state=dict(input_tokens=9))),
        _fact(case, selected["invocation_id"], dict(state=dict(status="submitting", input_tokens=11))),
        _fact(case, selected["invocation_id"], dict(state=dict(status="failed", input_tokens=999)), step=0),
        _fact(case, selected["invocation_id"], {}, step=0),
        _fact(
            case,
            selected["invocation_id"],
            dict(
                state=dict(
                    status="response_completed",
                    input_tokens=17,
                    output_tokens=5,
                    provider_response_id="resp_synthetic",
                )
            ),
        ),
    ]
    output = uuid4()
    rows.append(
        _fact(
            case,
            selected["invocation_id"],
            dict(state=dict(status="completed", output_record_id=str(output))),
        )
    )
    for index in range(130):
        rows.append(
            _fact(
                case,
                selected["invocation_id"],
                dict(state=dict(status="outcome_unknown", input_tokens=999)),
                step=index,
            )
        )
        rows.append(
            _fact(
                case,
                irrelevant["invocation_id"],
                dict(state=dict(status="failed"), irrelevant="SYNTHETIC history"),
                step=index,
                bound=late,
            )
        )
    with case.repo.database.transaction() as tx:
        initial = [
            dict(old, input_tokens=9),
            irrelevant,
            dict(
                selected,
                status="completed",
                input_tokens=17,
                output_tokens=5,
                provider_response_id="resp_synthetic",
                output_record_id=output,
            ),
        ]
        insert_rows(
            tx,
            "execution_attempt_states",
            [
                dict(
                    project_id=case.project,
                    run_id=case.run_id,
                    attempt_id=item["invocation_id"],
                    stage=item["stage"],
                    descriptor=json_text(_wire(item)),
                    revision=rev,
                )
                for item, rev in zip(initial, [3, 2, 8], strict=True)
            ],
            json_columns=("descriptor",),
        )
        for offset in range(0, len(rows), 64):
            insert_rows(
                tx,
                "execution_entries",
                rows[offset : offset + 64],
                json_columns=("archive_views", "archive_payloads"),
            )
    case.journal = WritingJournal(case.repo, case.project)
    case.old, case.selected, case.irrelevant = old, selected, irrelevant
    case.late_source, case.output = late_source, output
    case.selected_tail = next(
        row["entry_id"] for row in reversed(rows) if row["attempt_id"] == selected["invocation_id"]
    )
    return case


def test_selected_stage_keeps_multiple_attempts_status_usage_and_reads_compact_pages(
    attempts_case, monkeypatch
):
    case = attempts_case
    calls, original = [], attempt_projection.query
    selected = {case.old["invocation_id"], case.selected["invocation_id"]}

    def capture(tx, sql, **params):
        calls.append((sql, params))
        if "data->'state' AS state" in sql:
            assert set(params["ids"]) <= selected
        if "data->'attempt' AS attempt" in sql:
            assert params["stage"] == "draft"
        return original(tx, sql, **params)

    monkeypatch.setattr(attempt_projection, "query", capture)
    rows = case.journal.attempts(case.run_id, "draft")
    expected_old = dict(case.old, input_tokens=9)
    expected = dict(
        case.selected,
        status="completed",
        input_tokens=17,
        output_tokens=5,
        provider_response_id="resp_synthetic",
        output_record_id=case.output,
    )
    assert rows == [expected_old, expected]
    folds = [sql for sql, _ in calls if "data->'state' AS state" in sql]
    assert folds == []
    assert any("execution_attempt_states" in sql for sql, _ in calls)
    calls.clear()
    assert case.journal.attempts(case.run_id, "draft") == rows
    assert len(calls) == 1
    assert not any("archive_views" in sql or "archive_payloads" in sql for sql, _ in calls)
    assert case.repo._read_authorization.get() is None
    assert attempt_usage(case.journal, rows[-1], 1000) == dict(input=17, output=5)


def test_other_stage_generation_withdrawal_does_not_block_selected_or_absent_stage(attempts_case):
    case = attempts_case
    assert case.journal.attempts(case.run_id, "review")
    DependencyLedger(case.repo).invalidate(
        case.project, case.late_source.ref, reason="SYNTHETIC later stage withdrawal", category="access"
    )
    assert case.journal.invocation(case.run_id, "draft")["output_record_id"] == case.output
    assert case.journal.attempts(case.run_id, "plan") == []
    with pytest.raises(AccessDenied):
        case.journal.attempts(case.run_id, "review")


@pytest.mark.parametrize("denial", ("entry", "historical_entry", "membership"))
def test_selected_entry_or_membership_denial_is_fresh_after_warm_projection(attempts_case, denial):
    case = attempts_case
    assert case.journal.invocation(case.run_id, "draft")["status"] == "completed"
    with case.repo.database.transaction() as tx:
        if denial in ("entry", "historical_entry"):
            entry = case.selected_tail
            if denial == "historical_entry":
                entry = query(
                    tx,
                    "SELECT entry_id FROM execution_entries WHERE project_id=:p AND run_id=:r AND attempt_id=:a ORDER BY revision LIMIT 1",
                    p=case.project,
                    r=case.run_id,
                    a=case.selected["invocation_id"],
                ).scalar_one()
            query(
                tx,
                "INSERT INTO execution_entry_denials VALUES(:p,:entry,:event,'SYNTHETIC selected denial')",
                p=case.project,
                entry=entry,
                event=uuid4(),
            )
        else:
            query(
                tx,
                "UPDATE project_members SET role='editor' WHERE project_id=:p AND actor_id=:actor",
                p=case.project,
                actor=case.repo.actor_id,
            )
    with pytest.raises(AccessDenied):
        case.journal.invocation(case.run_id, "draft")


def test_projection_storage_is_per_attempt_and_transactional(attempts_case):
    case = attempts_case
    before = case.journal.attempts(case.run_id, "draft")
    with case.repo.database.transaction() as tx:
        count = query(
            tx,
            "SELECT count(*) FROM execution_attempt_states WHERE project_id=:p AND run_id=:r",
            p=case.project,
            r=case.run_id,
        ).scalar_one()
        assert count == 3
    with pytest.raises(RuntimeError, match="rollback"):
        with case.repo.database.transaction() as tx:
            from podgen.persistence.private_journal.contracts import Step
            from podgen.persistence.private_journal.steps import changes

            step = Step(
                case.run_id,
                case.selected["invocation_id"],
                case.bound["set_id"],
                "observation",
                state=dict(status="failed"),
            )
            for statement in changes(case.project, step, case.revision + 1):
                tx.execute(statement)
            assert (
                query(
                    tx,
                    "SELECT descriptor->>'status' FROM execution_attempt_states WHERE project_id=:p AND run_id=:r AND attempt_id=:a",
                    p=case.project,
                    r=case.run_id,
                    a=case.selected["invocation_id"],
                ).scalar_one()
                == "failed"
            )
            raise RuntimeError("rollback")
    assert case.journal.attempts(case.run_id, "draft") == before


def test_archiving_a_diagnostic_cannot_change_stage_state(attempts_case):
    case = attempts_case
    before = case.journal.attempts(case.run_id, "draft")
    with case.repo.database.transaction() as tx:
        insert_rows(
            tx,
            "execution_entries",
            [_fact(case, case.selected["invocation_id"], dict(state=dict(status="failed")))],
            json_columns=("archive_views", "archive_payloads"),
        )
    assert case.journal.attempts(case.run_id, "draft") == before


@pytest.mark.parametrize("observations", [0, 128, 4096])
def test_current_read_cost_does_not_grow_with_repeated_observations(attempts_case, observations):
    from sqlalchemy import event

    case = attempts_case
    expected = case.journal.attempts(case.run_id, "draft")
    with case.repo.database.transaction() as tx:
        for offset in range(0, observations, 64):
            rows = [
                _fact(
                    case,
                    case.selected["invocation_id"],
                    dict(state=dict(status="response_completed")),
                    step=0,
                )
                for _ in range(min(64, observations - offset))
            ]
            insert_rows(tx, "execution_entries", rows, json_columns=("archive_views", "archive_payloads"))
    statements = []

    def capture(conn, cursor, sql, params, context, many):
        statements.append(sql)

    event.listen(case.repo.database.engine, "before_cursor_execute", capture)
    try:
        assert case.journal.attempts(case.run_id, "draft") == expected
    finally:
        event.remove(case.repo.database.engine, "before_cursor_execute", capture)
    assert len(statements) == 1
    assert not any("data->'state'" in sql or "archive_payloads" in sql for sql in statements)


def test_stage_batch_reads_one_descriptor_set_and_keeps_withdrawal_scope(attempts_case, monkeypatch):
    case = attempts_case
    case.journal.attempts_many(case.run_id, ["draft", "review", "plan"])
    calls, original = [], attempt_projection.query

    def capture(tx, sql, **params):
        calls.append(sql)
        return original(tx, sql, **params)

    monkeypatch.setattr(attempt_projection, "query", capture)
    with case.journal.read_operation():
        grouped = case.journal.attempts_many(case.run_id, ["draft", "review", "plan"])
        assert [len(grouped[s]) for s in ("draft", "review", "plan")] == [2, 1, 0]
        first = case.journal.attempts(case.run_id, "draft")
        first[-1]["status"] = "modified_by_reader"
        assert grouped["draft"] == case.journal.attempts(case.run_id, "draft")
        assert case.journal.attempts(case.run_id, "plan") == []
        assert len(calls) == 1
    assert grouped["draft"] == case.journal.attempts(case.run_id, "draft")
    assert len(calls) == 2
    DependencyLedger(case.repo).invalidate(
        case.project, case.late_source.ref, reason="SYNTHETIC batch withdrawal", category="access"
    )
    assert case.journal.attempts_many(case.run_id, ["draft", "plan"]) == {
        "draft": grouped["draft"],
        "plan": [],
    }
    with pytest.raises(AccessDenied):
        case.journal.attempts_many(case.run_id, ["draft", "review"])


def test_writing_handoff_shares_one_current_read_with_budgets_and_skips_unrelated_history(attempts_case):
    from types import SimpleNamespace

    from sqlalchemy import event

    from podgen.runtime.editorial import run_gateway
    from podgen.runtime.editorial.recovery import RecoveryRequest
    from podgen.runtime.editorial.usage import prior_attempt_usage

    case = attempts_case
    DependencyLedger(case.repo).invalidate(
        case.project, case.late_source.ref, reason="SYNTHETIC unrelated review", category="access"
    )
    run = SimpleNamespace(
        command=SimpleNamespace(run_id=case.run_id),
        manifest=dict(stages=["plan", "draft"], command=dict(limits=dict(max_total_input_tokens=1000))),
        resumed=True,
    )
    calls = []

    def capture(conn, cursor, sql, params, context, many):
        calls.append(sql)

    event.listen(case.repo.database.engine, "before_cursor_execute", capture)
    try:
        assert prior_attempt_usage(case.journal, case.old, SimpleNamespace(output_limit=1000)) == dict(
            input=0, output=0
        )
        assert not calls
        gateway = run_gateway.bind(case.journal, run, None, None, None, RecoveryRequest(), None, {})
        assert gateway.total_input_ceiling == 1000
        assert sum("execution_attempt_states" in sql for sql in calls) == 1
        assert not any("archive_payloads" in sql for sql in calls)
        run.manifest["stages"].append("review")
        with pytest.raises(AccessDenied):
            run_gateway.bind(case.journal, run, None, None, None, RecoveryRequest(), None, {})
    finally:
        event.remove(case.repo.database.engine, "before_cursor_execute", capture)


def test_stage_lookup_uses_the_committed_attempt_header(attempts_case):
    from podgen.persistence.private_journal.attempt_projection import stage_for_attempt

    case = attempts_case
    assert stage_for_attempt(case.journal, case.run_id, case.selected["invocation_id"]) == "draft"
    assert stage_for_attempt(case.journal, case.run_id, uuid4()) is None
