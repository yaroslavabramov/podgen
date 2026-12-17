"""Writing input scope and immutable source bindings."""

from uuid import uuid4

import pytest

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.persistence.database import query
from podgen.persistence.private_journal.inputs import bind
from tests.support.private_journal_core import private as private_fixture

private = private_fixture


def test_input_extension_keeps_previous_sources_and_run_scope(private):
    from tests.support.private_journal_core import prepare_private

    repo, project, command = private
    other = prepare_private(repo, project)
    ref = RuntimeRef(record_kind="user_input", record_id=uuid4())
    repo.append_runtime(project, ref, dict(text="shared reference"))
    bound = bind(repo, project, command.run_id, generation=[ref])
    assert bind(repo, project, command.run_id, generation=[ref]) == bound
    with repo.database.read_transaction() as tx:

        def sources(run, boundary):
            return set(
                query(
                    tx,
                    "SELECT identity FROM writing_inputs WHERE project_id=:p AND run_id=:r AND id<=:bound",
                    p=project,
                    r=run,
                    bound=boundary,
                ).scalars()
            )

        initial = sources(command.run_id, command.last_input_id)
        assert initial and str(ref.record_id) not in initial
        assert sources(command.run_id, bound) == initial | {str(ref.record_id)}
        assert str(ref.record_id) not in sources(other.run_id, other.last_input_id)


def test_generation_cannot_import_a_private_runtime(private):
    repo, project, command = private
    ref = RuntimeRef(record_kind="user_input", record_id=uuid4())
    repo.append_runtime(project, ref, dict(text="internal"), audience="evaluator")
    bind(repo, project, command.run_id, evaluation=[ref])
    with pytest.raises(AccessDenied):
        bind(repo, project, command.run_id, generation=[ref])


def test_concurrent_additions_keep_both_inputs_and_retry_without_duplicates(private):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    repo, project, command = private
    ready = Barrier(2)
    refs = [RuntimeRef(record_kind="user_input", record_id=uuid4()) for _ in range(2)]
    for ref in refs:
        repo.append_runtime(project, ref, dict(text=str(ref.record_id)))

    def add(ref):
        ready.wait(timeout=5)
        return bind(repo, project, command.run_id, evaluation=[ref])

    with ThreadPoolExecutor(max_workers=2) as pool:
        inputs = dict(zip(pool.map(add, refs), refs, strict=True))
    assert len(inputs) == 2
    assert bind(repo, project, command.run_id, evaluation=refs) == max(inputs)
    with repo.database.read_transaction() as tx:
        rows = query(
            tx,
            """SELECT id,identity FROM writing_inputs
            WHERE project_id=:p AND run_id=:r AND id>:start""",
            p=project,
            r=command.run_id,
            start=command.last_input_id,
        )
        assert sorted(rows) == sorted((i, str(ref.record_id)) for i, ref in inputs.items())


def test_step_cannot_use_another_runs_input(private):
    from dataclasses import replace

    from podgen.persistence.private_journal.store import save
    from podgen.runtime.editorial.journal import WritingJournal
    from tests.support.private_journal_core import prepare_private

    repo, project, command = private
    other = prepare_private(repo, project)
    journal = WritingJournal(repo, project)
    with pytest.raises(AccessDenied):
        save(journal, replace(command, last_input_id=other.last_input_id))
    save(journal, command)
