"""Measure actual lookup plans for current attempts with unrelated stage history."""

from uuid import uuid4

import pytest
from sqlalchemy import event

from podgen.persistence.batch_insert import insert_rows
from podgen.persistence.database import json_text, query
from podgen.persistence.private_journal.store import save
from podgen.persistence.runtime_access import _SOURCES
from podgen.runtime.editorial.journal import WritingJournal
from tests.support.model_step_publication import create_run
from tests.support.private_journal_core import private as private


def nodes(plan):
    yield plan
    for child in plan.get("Plans", []):
        yield from nodes(child)


@pytest.mark.parametrize("history_size", [0, 128, 4096])
def test_stage_lookup_uses_one_indexed_query_for_large_history(repo, scope, history_size):
    journal, command, _ = create_run(repo, scope)
    original = journal.prepare(command.run_id, "draft", {}, {})
    with repo.database.transaction() as tx:
        for start in range(0, history_size, 128):
            insert_rows(
                tx,
                "execution_attempt_states",
                [
                    dict(
                        project_id=scope[0],
                        run_id=command.run_id,
                        attempt_id=uuid4(),
                        stage="review",
                        descriptor=json_text({"stage": "review", "attempt_index": index}),
                        revision=index + 2,
                    )
                    for index in range(start, min(history_size, start + 128))
                ],
                json_columns=("descriptor",),
            )
        query(tx, "ANALYZE execution_attempt_states")

    captured = []

    def capture(conn, cursor, sql, params, context, many):
        captured.append((sql, params))

    event.listen(repo.database.engine, "before_cursor_execute", capture)
    try:
        assert journal.attempts(command.run_id, "draft") == [original]
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", capture)
    assert len(captured) == 1
    sql, params = captured[0]
    assert "execution_attempt_states" in sql and "FULL JOIN" not in sql
    with repo.database.read_transaction() as tx:
        plan = tx.exec_driver_sql("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, params).scalar_one()[0]
    visits = [n for n in nodes(plan["Plan"]) if n.get("Relation Name") == "execution_attempt_states"]
    assert visits
    scanned = sum((n["Actual Rows"] + n.get("Rows Removed by Filter", 0)) * n["Actual Loops"] for n in visits)
    assert sum(n["Actual Rows"] for n in visits) == 1
    if history_size >= 4096:
        assert scanned == 1, visits


def test_provenance_reads_only_the_linked_entries_with_unrelated_history(private):
    from podgen.domain.contracts.common import RuntimeRef

    repo, project, prepared = private
    save(WritingJournal(repo, project), prepared)
    result = RuntimeRef(record_id=uuid4(), record_kind="tool_execution")
    repo.append_runtime(project, result, {"text": "synthetic"}, audience="evaluator")
    with repo.database.transaction() as tx:
        query(
            tx,
            "INSERT INTO semantic_execution_links(project_id,runtime_record_id,entry_id) VALUES(:p,:r,:e)",
            p=project,
            r=result.record_id,
            e=prepared.entry_id,
        )
        query(
            tx,
            """INSERT INTO execution_entries(project_id,run_id,entry_id,revision,
                   checkpoint_kind,operation_id,attempt_id,last_input_id)
               SELECT :p,:r,gen_random_uuid(),n,
                   'observation',gen_random_uuid(),:attempt,:s
               FROM generate_series(2,4097) n""",
            p=project,
            r=prepared.run_id,
            attempt=prepared.attempt_id,
            s=prepared.last_input_id,
        )
        query(tx, "ANALYZE execution_entries")
        params = dict(p=project, records=[result.record_id])
        row = query(tx, _SOURCES, **params).mappings().one()
        assert row["last_input_id"] == prepared.last_input_id and not row["denied"]
        plan = query(tx, "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + _SOURCES, **params).scalar_one()[0]
        reads = [n for n in nodes(plan["Plan"]) if n.get("Relation Name") == "execution_entries"]
        assert (
            sum((n["Actual Rows"] + n.get("Rows Removed by Filter", 0)) * n["Actual Loops"] for n in reads)
            == 1
        ), reads
