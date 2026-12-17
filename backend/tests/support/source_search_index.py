"""Shared source search index test inputs and helpers."""

from podgen.runtime.editorial.journal import WritingJournal


def admitted(repo, project):
    journal = WritingJournal(repo, project)
    # Test fixture stands in for an admitted immutable input; the production FK/ACL checks are real.
    ref = journal.record(dict(contract="retrieval-test-input/1"))
    return journal, ref


def writing_run(journal, ref):
    """Give the same packet to a separate persisted writing run."""
    from tests.support.model_step_publication import create_run

    _, command, _ = create_run(journal.repo, (journal.project,))
    journal.execution.prepare(command.run_id, evaluation=[ref])
    return command.run_id
