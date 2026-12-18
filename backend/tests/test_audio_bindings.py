"""A synthesis checkpoint can reuse precise, freshly checked semantic input bindings."""

from dataclasses import replace
from uuid import uuid4

from podgen.persistence.database import query
from podgen.persistence.private_journal.inputs import bind
from podgen.persistence.private_journal.store import save
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.recording.journal import AudioJournal
from tests.support.private_journal_core import private as private_fixture

private = private_fixture


def _policy(repo, project, producer, *inputs):
    return repo.create(
        project,
        "Policy",
        dict(policy_kind="data", rules={"test": str(uuid4())}),
        producer=producer,
        operation_id=uuid4(),
        input_refs=inputs,
    ).ref


def _source(private, producer, *, extra=False):
    repo, project, command = private
    leaf = _policy(repo, project, producer)
    root = _policy(repo, project, producer, _policy(repo, project, producer, leaf))
    bound = bind(repo, project, command.run_id, evaluation=[root])
    checkpoint = replace(command, last_input_id=bound, kind="observation")
    save(WritingJournal(repo, project), checkpoint)
    journal = AudioJournal(repo, project, uuid4())
    payload = dict(root=root.model_dump(mode="json"))
    if extra:
        payload["second"] = _policy(repo, project, producer).model_dump(mode="json")
    result = journal.put("source", payload)
    with repo.database.transaction() as tx:
        query(
            tx,
            """INSERT INTO semantic_execution_links(project_id,runtime_record_id,entry_id)
                     VALUES(:p,:r,:e)""",
            p=project,
            r=result.record_id,
            e=checkpoint.entry_id,
        )
    return journal, payload, leaf, bound
