"""Read a real private archive without provider requests or a model replay."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from podgen.domain.errors import AccessDenied
from podgen.persistence.database import query
from podgen.runtime.editorial.contracts import WritingRunCommand, command_payload
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.editorial.profiles import create_profile
from podgen.runtime.editorial.turns import TurnJournal
from podgen.runtime.evaluation.export import export_run
from podgen.runtime.models.contracts import WireReply
from podgen.runtime.requests.source_tool_contract import create as create_tools


@pytest.fixture
def archive(repo, scope):
    project = scope[0]
    journal = WritingJournal(repo, project)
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
            materials_blob=journal.blob(b'{"exact":"materials"}').model_dump(mode="json"),
            source_tool_contract=create_tools(SimpleNamespace(name="production/1")),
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


def test_final_check_rejects_late_local_withdrawal_and_preserves_previous_export(
    archive, tmp_path, monkeypatch
):
    from podgen.runtime.evaluation import export as writing_export

    # The synthetic run has no imported editorial input to export.
    monkeypatch.setattr(
        "podgen.runtime.evaluation.editorial_input_export.export_inputs", lambda *a, **k: None
    )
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
