"""Check the provenance of required runtime roots together in one snapshot."""

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.persistence.execution.live import INPUT_BATCH, authorize_many
from podgen.persistence.execution.runtime_bindings import authorize_with_artifacts


def authorize_closure(repo, facts, project, references, *, artifacts=None):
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
            sets.add(source["last_input_id"])
        pending.extend(ref.record_id for ref in facts.references.get(key, ()) if isinstance(ref, RuntimeRef))
    if sets:
        if artifacts and max(len(artifacts), len(sets)) <= INPUT_BATCH:
            facts.bound_artifacts.update(authorize_with_artifacts(repo, facts.tx, project, sets, artifacts))
        else:
            authorize_many(repo, facts.tx, project, sets)
    facts.checked_provenance.update(key for key in visited if key in facts.rows)
