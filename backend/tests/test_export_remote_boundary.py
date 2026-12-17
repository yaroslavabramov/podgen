"""An export selection must not freeze authorization across revocation."""

from io import BytesIO
from uuid import uuid4

import pytest

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.runtime.evaluation import export_archive
from podgen.runtime.evaluation.contracts import WritingRunCommand, command_payload
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.evaluation.profiles import create_profile
from podgen.runtime.models.contracts import WireReply
from tests.authorization_helpers import withdraw_blob


def test_revoke_dependency_after_selection_discards_event_export(repo, scope, tmp_path):
    from podgen.persistence.private_journal.archive_pages import snapshot

    project, _ = scope
    source = RuntimeRef(record_kind="user_input", record_id=uuid4())
    repo.append_runtime(project, source, dict(frozen="independent source"))
    private_blob = repo.save_blob(project, BytesIO(b"Synthetic private B-only dependency"), "text/plain")
    private = RuntimeRef(record_kind="user_input", record_id=uuid4())
    repo.append_runtime(project, private, dict(blob=private_blob.model_dump(mode="json")))
    profile = create_profile(repo, project, model="gpt-6.1-sol", context_limit=100000).ref
    command = WritingRunCommand(
        run_id=uuid4(),
        project_id=project,
        actor_id=repo.actor_id,
        case_id="remote-export-boundary",
        author_ref=source,
        writer_profile_ref=profile,
        reviewer_profile_ref=profile,
    )
    journal = EvaluationJournal(repo, project)
    journal.create_run(command, dict(command=command_payload(command)))
    invocation = journal.prepare(command.run_id, "fact-review", {}, {})
    A = journal.event(invocation, "probe_A", reply=WireReply(b'{"safe":"A response"}'))
    # B has a genuinely different frozen input generation from A.
    journal.execution.prepare(command.run_id, evaluation=[private])
    B = journal.event(invocation, "probe_B", data=dict(private_dependency=private.model_dump(mode="json")))
    assert "response_blob" not in journal.read(B)
    assert journal.read(A)["event_kind"] == "probe_A"
    with snapshot(journal, command.run_id, [invocation]) as selected:
        withdraw_blob(repo, project, private_blob)
        with pytest.raises(AccessDenied), journal.read_operation():
            export_archive._events(
                journal,
                invocation,
                tmp_path / "archive",
                tmp_path,
                selection=selected[invocation["invocation_id"]],
            )
    assert not list((tmp_path / "archive").rglob("*"))
    assert repo._read_authorization.get() is None
