"""Check the provenance of required runtime roots together in one snapshot."""

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.persistence.execution.live import authorize_many


def authorize_closure(repo, facts, project, references):
    """Follow only required runtime edges. Speculative metadata grants no access."""
    pending = [ref.record_id for ref in references]
    visited, sets = set(), set()
    while pending:
        identity = pending.pop()
        key = project, identity
        if key in visited or key in facts.checked_provenance:
            continue
        visited.add(key)
        for source in facts.semantic_sources.get(key, ()):
            if source["denied"]:
                raise AccessDenied()
            sets.add(source["input_set_id"])
        row = facts.rows.get(key)
        if row is not None and row["execution_input_set_id"] is not None:
            sets.add(row["execution_input_set_id"])
        else:
            pending.extend(
                ref.record_id for ref in facts.references.get(key, ()) if isinstance(ref, RuntimeRef)
            )
    if sets:
        authorize_many(repo, facts.tx, project, [(identity, False) for identity in sets])
    facts.checked_provenance.update(key for key in visited if key in facts.rows)
