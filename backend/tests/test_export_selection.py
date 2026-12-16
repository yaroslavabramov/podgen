"""Read a real private archive without provider requests or a model replay."""

import json
from uuid import uuid4

import pytest
from sqlalchemy import event

from podgen.domain.errors import AccessDenied
from podgen.persistence.database import query
from podgen.persistence.execution.live import StaleInputs
from podgen.persistence.private_journal import archive_pages
from podgen.runtime.evaluation.contracts import WritingRunCommand, command_payload
from podgen.runtime.evaluation.export import export_run
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.evaluation.model_turns import TurnJournal
from podgen.runtime.evaluation.physical_turn import FIELDS
from podgen.runtime.evaluation.profiles import create_profile
from podgen.runtime.models.contracts import WireReply


@pytest.fixture
def archive(repo, scope):
    project = scope[0]
    journal = EvaluationJournal(repo, project)
    profile = create_profile(repo, project, model="gpt-6.1-sol", context_limit=100000).ref
    command = WritingRunCommand(
        run_id=uuid4(),
        project_id=project,
        actor_id=repo.actor_id,
        case_id="export",
        author_ref=journal.record(dict(synthetic=True), kind="user_input"),
        writer_profile_ref=profile,
        reviewer_profile_ref=profile,
    )
    stages = ["draft", "fact-review"]
    journal.create_run(
        command,
        dict(
            command=command_payload(command),
            stages=stages,
            created_at="2026-01-10T00:00:00+00:00",
            behavior_profile="production/1",
            materials_blob=journal.blob(b'{"exact":"materials"}').model_dump(mode="json"),
            source_tool_contract=dict(
                version="frozen-corpus-tools/1",
                definitions=[dict(type="function", name="read_source", parameters={})],
                max_model_turns=12,
                max_tool_calls=24,
            ),
        ),
    )
    for stage in stages:
        root = journal.prepare(command.run_id, stage, dict(stage=stage), {})
        for index in range(3):
            turn = TurnJournal(journal, root, index)
            physical = turn.prepare(dict(stage=stage, turn=index))
            phase = turn.publication(physical)
            for item in range(23):
                phase.event("probe", data=dict(item=item), reply=WireReply(b'{"exact":"reply"}'))
            phase.commit()
    return journal, command.run_id


def test_export_uses_only_selected_attempt_pages_and_one_physical_snapshot(archive, tmp_path):
    journal, run_id = archive
    folder = tmp_path / "export"
    sql = []

    def capture(conn, cursor, statement, parameters, context, many):
        sql.append(statement)

    event.listen(journal.repo.database.engine, "before_cursor_execute", capture)
    try:
        result = export_run(journal.repo, journal.project, run_id, folder)
    finally:
        event.remove(journal.repo.database.engine, "before_cursor_execute", capture)
    assert len([s for s in sql if "FROM execution_step_states" in s]) == 1
    assert len([s for s in sql if "FROM execution_attempt_states" in s]) == 1
    assert len([s for s in sql if "e.archive_payloads" in s and "ORDER BY e.revision LIMIT" in s]) == 2
    assert len(sql) <= 32, sql
    assert result["input_tokens"] == result["output_tokens_known"] == 0
    for stage in ("draft", "fact-review"):
        path = folder / "archive" / stage
        events = json.loads((path / "events.json").read_bytes())
        assert len(events) == 69
        assert (path / "068-probe-response_blob.json").read_bytes() == b'{"exact":"reply"}'
        for index in range(3):
            physical = path / f"turns/{index:03d}"
            assert tuple(json.loads((physical / "state.json").read_bytes())) == FIELDS
            assert json.loads((physical / "request.json").read_bytes()) == dict(stage=stage, turn=index)
            assert (
                json.loads((physical / "events.json").read_bytes()) == events[index * 23 : (index + 1) * 23]
            )
    assert journal.repo._read_authorization.get() is None


def test_final_check_rejects_late_local_withdrawal_and_preserves_previous_export(
    archive, tmp_path, monkeypatch
):
    from podgen.runtime.evaluation import export as writing_export

    journal, run_id = archive
    folder = tmp_path / "export"
    export_run(journal.repo, journal.project, run_id, folder)
    (folder / "run.json").write_bytes(b"previous complete summary")
    (folder / "inputs.json").write_bytes(b"previous complete inputs")
    write = writing_export._write

    def revoke_after_last_write(path, value):
        write(path, value)
        if path.name == "run.json":
            with journal.repo.database.transaction() as tx:
                query(
                    tx,
                    "DELETE FROM project_members WHERE project_id=:p AND actor_id=:a",
                    p=journal.project,
                    a=journal.repo.actor_id,
                )

    monkeypatch.setattr(writing_export, "_write", revoke_after_last_write)
    with journal.read_operation():
        assert journal.run(run_id) is not None
        with pytest.raises(AccessDenied):
            export_run(journal.repo, journal.project, run_id, folder)
        assert journal.run(run_id) is not None  # The caller still owns its original snapshot.
    with pytest.raises(AccessDenied):
        journal.run(run_id)
    assert (folder / "run.json").read_bytes() == b"previous complete summary"
    assert (folder / "inputs.json").read_bytes() == b"previous complete inputs"
    assert not list(tmp_path.glob(".export-stage-*"))


def test_archive_refreshes_stale_inputs_after_releasing_its_snapshot(archive, monkeypatch):
    journal, run_id = archive
    root = journal.invocation(run_id, "draft")
    original = archive_pages.authorize_history
    refreshed = []
    identity = uuid4()

    def once(*args):
        if not refreshed:
            raise StaleInputs(journal.project, [identity])
        return original(*args)

    def refresh(repo, project, ids):
        assert repo is journal.repo and project == journal.project
        state = repo._read_authorization.get()
        assert state is None or state.transaction is None
        refreshed.extend(ids)

    monkeypatch.setattr(archive_pages, "authorize_history", once)
    monkeypatch.setattr("podgen.persistence.execution.inputs.refresh_stale", refresh)
    assert sum(map(len, archive_pages.event_pages(journal, root))) == 69
    assert refreshed == [identity]
