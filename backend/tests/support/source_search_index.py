"""Shared source search index test inputs and helpers."""

from podgen.runtime.evaluation.journal import EvaluationJournal


def admitted(repo, project):
    journal = EvaluationJournal(repo, project)
    # Test fixture stands in for an admitted immutable input; the production FK/ACL checks are real.
    ref = journal.record(dict(contract="retrieval-test-input/1"))
    return journal, ref
