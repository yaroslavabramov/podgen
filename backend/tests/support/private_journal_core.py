"""Shared private journal core test inputs and helpers."""

from uuid import uuid4

import pytest

from podgen.persistence.execution.inputs import bind
from podgen.persistence.private_journal.contracts import Checkpoint, HeadChange
from podgen.runtime.evaluation.contracts import WritingRunCommand, command_payload
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.evaluation.profiles import create_profile


@pytest.fixture
def private(repo, scope):
    return repo, scope[0], prepare_private(repo, scope[0])


def prepare_private(repo, project):
    journal = EvaluationJournal(repo, project)
    profile = create_profile(repo, project, model="gpt-6.1-sol", context_limit=100000).ref
    author = journal.record(dict(contract="synthetic-private-core/1"), kind="user_input")
    run = WritingRunCommand(
        run_id=uuid4(),
        project_id=project,
        actor_id=repo.actor_id,
        case_id="private-core",
        author_ref=author,
        writer_profile_ref=profile,
        reviewer_profile_ref=profile,
    )
    journal.create_run(run, dict(command=command_payload(run)))
    bound = bind(repo, project, run.run_id, [dict(purpose="evaluation", ref=author.model_dump(mode="json"))])
    root = dict(run_id=run.run_id, invocation_id=uuid4())
    command = Checkpoint(
        run_id=root["run_id"],
        attempt_id=root["invocation_id"],
        operation_id=uuid4(),
        kind="attempt_prepared",
        input_set_id=bound["set_id"],
        expected_revision=0,
        data=dict(stage="draft"),
        head=HeadChange(phase="prepared"),
    )
    return command
