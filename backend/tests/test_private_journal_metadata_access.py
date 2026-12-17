"""Joined ownership reads preserve distinct run-owner and archive-evaluator contracts."""

from dataclasses import replace
from uuid import uuid4, uuid5

import pytest

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.persistence.database import query
from podgen.persistence.private_journal.archive import ExecutionArchiveAdapter
from podgen.persistence.private_journal.store import save
from podgen.persistence.repository import Repository
from podgen.runtime.editorial.journal import WritingJournal
from tests.support.private_journal_core import private as private


def test_foreign_evaluator_archive_access_is_fresh_and_does_not_grant_run_ownership(private):
    repo, project, command = private
    reference = RuntimeRef(record_kind="tool_execution", record_id=uuid5(command.entry_id, "read"))
    command = replace(
        command,
        views=(
            dict(
                record_id=str(reference.record_id),
                record_kind=reference.record_kind,
                payload=dict(synthetic="complete private record"),
            ),
        ),
    )
    save(WritingJournal(repo, project), command)
    actor = uuid4()
    with repo.database.transaction() as tx:
        query(tx, "INSERT INTO project_members VALUES(:p,:a,'evaluator')", p=project, a=actor)
    other = Repository(repo.database, repo.objects, actor, purpose="evaluation")
    archive, journal = ExecutionArchiveAdapter(other, project), WritingJournal(other, project)
    assert archive.read(reference) == dict(synthetic="complete private record")
    with pytest.raises(AccessDenied):
        journal.run(command.run_id)
    with repo.database.transaction() as tx:
        query(
            tx,
            "UPDATE project_members SET role='viewer' WHERE project_id=:p AND actor_id=:a",
            p=project,
            a=actor,
        )
    with pytest.raises(AccessDenied):
        archive.read(reference)
    with pytest.raises(AccessDenied):
        journal.run(uuid4())


def test_missing_run_does_not_skip_fresh_membership_checks(private):
    repo, project, _ = private
    journal = WritingJournal(repo, project)
    absent = uuid4()
    assert journal.run(absent) is None
    with repo.database.transaction() as tx:
        query(
            tx, "DELETE FROM project_members WHERE project_id=:p AND actor_id=:a", p=project, a=repo.actor_id
        )
    with pytest.raises(AccessDenied):
        journal.run(absent)
