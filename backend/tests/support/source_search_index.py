"""Shared source search index test inputs and helpers."""

from podgen.runtime.editorial.journal import WritingJournal


def admitted(repo, project):
    journal = WritingJournal(repo, project)
    # Test fixture stands in for an admitted immutable input; the production FK/ACL checks are real.
    ref = journal.record(dict(contract="retrieval-test-input/1"))
    return journal, ref
