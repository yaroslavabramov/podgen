"""Shared reading audit memory test inputs and helpers."""

from podgen.runtime.evaluation.reading_audit.evidence import current_catalog
from tests.support.reading_audit_evidence import catalog


def setup(monkeypatch):
    m, corpus, root, _, _, journal, index = catalog(monkeypatch)
    values = current_catalog(journal, root, m, index, corpus)
    return m, values, index
