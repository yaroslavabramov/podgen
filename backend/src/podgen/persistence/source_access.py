"""Authorize source roots and collect tenant-local blobs for withdrawal tracking."""

from podgen.domain.contracts.common import ArtifactRef, BlobRef, RuntimeRef

from .access_facts import access_facts


def prefetch_sources(repo, tx, project, roots):
    """Load the bounded owner frontiers before checking each exact binding."""
    facts = access_facts(repo, tx)
    facts.artifacts.expand({ref.revision_id for ref in roots if isinstance(ref, ArtifactRef)})
    runtime_roots = [ref for ref in roots if isinstance(ref, RuntimeRef)]
    facts.runtimes.prefetch(project, runtime_roots)
    facts.prefetch_runtime_links()
    return facts


def authorized_source_hashes(repo, tx, project, roots):
    """Walk each reference once within the caller's authorized read."""
    facts = prefetch_sources(repo, tx, project, roots)
    hashes = set()
    seen = set()

    def visit(reference):
        identity = project, reference.model_dump_json()
        if identity in seen:
            return
        seen.add(identity)
        if isinstance(reference, BlobRef):
            facts.blobs.check(project, reference)
            hashes.add(reference.sha256)
            return
        if isinstance(reference, RuntimeRef):
            repo._runtime(tx, project, reference)
            references = facts.runtimes.references[project, reference.record_id]
        else:
            row = repo._authorize_artifact(tx, project, reference)
            if row["project_id"] != project:
                # Catalog configurations are fully authorized by
                # ScopeAccess, including their owner-scoped blobs and
                # publication grants. Their bytes are not local source
                # text and cannot enter a tenant's purge registry.
                return
            references = facts.artifacts.access_references(row)
        for linked in references:
            visit(linked)

    for root in roots:
        visit(root)
    return hashes
