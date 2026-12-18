"""Authorize source roots and collect their dependencies."""

from podgen.domain.contracts.common import ArtifactRef, RuntimeRef

from .access_facts import access_facts


def prefetch_sources(repo, tx, project, roots):
    """Load the bounded owner frontiers before checking each exact binding."""
    facts = access_facts(repo, tx)
    facts.artifacts.expand({ref.revision_id for ref in roots if isinstance(ref, ArtifactRef)})
    runtime_roots = [ref for ref in roots if isinstance(ref, RuntimeRef)]
    facts.runtimes.prefetch(project, runtime_roots)
    facts.prefetch_runtime_links()
    return facts


def resolved_inputs(repo, tx, project, roots):
    """Authorize the roots, then yield them with every record and file they require."""
    from .dependencies import dependency_closure

    for ref in roots:
        if isinstance(ref, ArtifactRef):
            repo._authorize_artifact(tx, project, ref)
        elif isinstance(ref, RuntimeRef):
            repo._runtime(tx, project, ref)
        else:
            repo._check_blob(tx, project, ref)
    yield from dependency_closure(tx, project, roots)
