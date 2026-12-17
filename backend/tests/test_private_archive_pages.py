"""Journal pagination preserves identities without unbounded metadata reads."""

from uuid import UUID, uuid4, uuid5

import pytest
from sqlalchemy import event

from podgen.domain.contracts.common import RuntimeRef
from podgen.persistence.batch_insert import insert_rows
from podgen.persistence.database import json_text, query
from podgen.persistence.private_journal import archive_pages, state
from podgen.runtime.editorial.journal import WritingJournal
from tests.support.private_journal_privacy import private_scope as private_scope


def _fact(case, index, revision, *, physical=False, event_views=()):
    row = dict(
        turn_index=index,
        invocation_id=str(uuid5(case.root["invocation_id"], f"source-turn:{index}")),
        root_invocation_id=str(case.root["invocation_id"]),
        request_record_id=str(case.request.record_id),
        status="prepared",
        input_tokens=None,
        output_tokens=None,
        provider_response_id=None,
    )
    data = dict(
        state=dict(
            status="submitting" if physical else "response_completed",
            input_tokens=index,
            output_tokens=None if physical else index + 1,
        )
    )
    if physical:
        data["physical"] = row
    return dict(
        project_id=case.project,
        run_id=case.run_id,
        entry_id=uuid4(),
        revision=revision,
        checkpoint_kind="observation",
        operation_id=uuid4(),
        attempt_id=case.root["invocation_id"],
        step_id=uuid5(case.root["invocation_id"], f"source-turn:{index}"),
        step_index=index,
        input_set_id=case.bound["set_id"],
        descriptor=json_text(row | data["state"]) if physical else None,
        records=event_views,
    )


def _turns(tx, rows):
    records = []
    for item in rows:
        for position, view in enumerate(item.pop("records")):
            event = view.get("event", {})
            records.append(
                dict(
                    project_id=item["project_id"],
                    entry_id=item["entry_id"],
                    position=position,
                    record_id=UUID(view["record_id"]),
                    record_kind=view["record_kind"],
                    event_kind=event.get("kind"),
                    source_turn_index=event.get("source_turn_index"),
                    payload=json_text(dict(full="SYNTHETIC full payload must not be selected")),
                )
            )
    if records:
        insert_rows(tx, "writing_records", records, json_columns=("payload",))
    turns = []
    for item in rows:
        if descriptor := item.pop("descriptor"):
            turns.append(
                dict(
                    {
                        k: item[k]
                        for k in ("project_id", "run_id", "attempt_id", "step_id", "step_index", "revision")
                    },
                    descriptor=descriptor,
                )
            )
    if turns:
        insert_rows(tx, "execution_step_states", turns, json_columns=("descriptor",))


@pytest.fixture
def archive_case(private_scope):
    case = private_scope
    case.root = dict(run_id=case.run_id, invocation_id=uuid4())
    case.request = RuntimeRef(record_kind="tool_execution", record_id=uuid4())
    case.repo.append_runtime(case.project, case.request, dict(synthetic=True), audience="evaluator")
    with case.repo.database.transaction() as tx:
        rows = []
        for index in reversed(range(130)):
            views = [dict(record_id=str(uuid4()), record_kind="tool_execution")]
            views.extend(
                dict(
                    record_id=str(uuid4()),
                    record_kind="tool_execution",
                    event=dict(kind=kind, source_turn_index=index),
                )
                for kind in ("probe", "diagnostic")
            )
            rows.append(_fact(case, index, len(rows) + 1, physical=True, event_views=views))
        for index in range(130):
            rows.append(_fact(case, index, len(rows) + 1))
        # A count candidate without a physical descriptor must not invent a turn.
        ghost = _fact(case, 130, len(rows) + 1)
        rows.append(ghost)
        for offset in range(0, len(rows), 64):
            _turns(tx, rows[offset : offset + 64])
            insert_rows(
                tx,
                "execution_entries",
                rows[offset : offset + 64],
            )
    case.journal = WritingJournal(case.repo, case.project)
    return case


def test_keyset_pages_match_complete_projection_without_payload_or_per_turn_queries(
    archive_case,
):
    case = archive_case
    expected_events = state.events(case.journal, case.root)
    expected_turns = state.turns(case.journal, case.root)
    statements = []

    def capture(conn, cursor, sql, params, context, many):
        statements.append(sql)

    event.listen(case.repo.database.engine, "before_cursor_execute", capture)
    try:
        events = list(archive_pages.event_pages(case.journal, case.root))
        turns = list(archive_pages.turn_pages(case.journal, case.root))
    finally:
        event.remove(case.repo.database.engine, "before_cursor_execute", capture)
    assert all(0 < len(page) <= 64 for page in [*events, *turns])
    assert [row for page in events for row in page] == expected_events
    assert [row for page in turns for row in page] == expected_turns
    assert len(expected_turns) == 130
    assert len(expected_events) == 260
    assert [event["sequence"] for event in expected_events] == [
        revision * 128 + index for revision in range(1, 131) for index in (1, 2)
    ]
    assert not any("c.payload" in sql or "SELECT * FROM execution_entries" in sql for sql in statements)
    turns_sql = [sql for sql in statements if "FROM execution_step_states" in sql]
    assert len(turns_sql) == 3  # The mutable descriptors are snapshotted once in pages of 64.
    assert all("LIMIT" in sql and "attempt_id=ANY" in sql for sql in turns_sql)
    assert not any("data->'physical'" in sql for sql in statements)
    assert case.repo._read_authorization.get() is None


def test_event_prefix_is_frozen_before_later_appends(archive_case):
    case = archive_case
    expected = state.events(case.journal, case.root)
    pages = archive_pages.event_pages(case.journal, case.root)
    first = next(pages)
    assert case.repo._read_authorization.get() is None
    view = dict(record_id=str(uuid4()), record_kind="tool_execution", event=dict(kind="too_late"))
    late = _fact(case, 0, 262, event_views=(view,))
    with case.repo.database.transaction() as tx:
        _turns(tx, [late])
        insert_rows(tx, "execution_entries", [late])
    assert [*first, *(row for page in pages for row in page)] == expected


def test_current_turns_read_descriptors_without_replaying_history(archive_case):
    case = archive_case
    expected = [row for page in archive_pages.turn_pages(case.journal, case.root) for row in page]
    statements = []

    def capture(conn, cursor, sql, params, context, many):
        statements.append(sql)

    event.listen(case.repo.database.engine, "before_cursor_execute", capture)
    try:
        assert state.turns(case.journal, case.root) == expected
        assert state.turn(case.journal, case.root, 65) == expected[65]
        assert state.turn(case.journal, case.root, 130) is None
    finally:
        event.remove(case.repo.database.engine, "before_cursor_execute", capture)
    assert any("execution_step_states" in sql for sql in statements)
    assert not any("writing_records" in sql or "data->'physical'" in sql for sql in statements)


def test_current_turn_uses_addressed_index_with_thousands_of_other_steps(archive_case, monkeypatch):
    from podgen.persistence.private_journal import current_state

    case = archive_case
    with case.repo.database.transaction() as tx:
        for offset in range(0, 4096, 64):
            rows = [_fact(case, 131 + i, 262 + i, physical=True) for i in range(offset, offset + 64)]
            _turns(tx, rows)
            insert_rows(tx, "execution_entries", rows)
        query(tx, "ANALYZE execution_step_states")
    plans = []
    original = current_state.query

    def measured(tx, sql, **params):
        if "FROM execution_step_states" in sql:
            plans.append(original(tx, "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, **params).scalar()[0])
        return original(tx, sql, **params)

    monkeypatch.setattr(current_state, "query", measured)
    assert state.turn(case.journal, case.root, 65)["turn_index"] == 65

    def nodes(plan):
        yield plan
        for child in plan.get("Plans", []):
            yield from nodes(child)

    scans = [
        node
        for plan in plans
        for node in nodes(plan["Plan"])
        if node.get("Relation Name") == "execution_step_states"
    ]
    assert scans
    assert any(
        node.get("Index Name") == "execution_step_states_turn"
        for plan in plans
        for node in nodes(plan["Plan"])
    )
    assert sum(node["Actual Rows"] * node["Actual Loops"] for node in scans) == 1
