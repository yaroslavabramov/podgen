"""Authorize source roots and collect tenant-local blobs for withdrawal tracking."""

from podgen.domain.contracts.common import ArtifactRef, BlobRef, RuntimeRef

from .access_facts import access_facts
from .read_authorization import authorization_state


def prefetch_sources(repo, tx, project, roots):
    """Load the bounded owner frontiers before checking each exact binding."""
    facts = access_facts(repo, tx)
    facts.artifacts.expand({ref.revision_id for ref in roots if isinstance(ref, ArtifactRef)})
    runtime_roots = [ref for ref in roots if isinstance(ref, RuntimeRef)]
    facts.runtimes.prefetch(project, runtime_roots)
    facts.prefetch_runtime_links()
    return facts


def resolved_inputs(repo, tx, project, roots):
    """Yield the exact resources authorized in a fresh source read, excluding prefetched rows."""
    facts = prefetch_sources(repo, tx, project, roots)
    for ref in roots:
        if isinstance(ref, ArtifactRef):
            repo._authorize_artifact(tx, project, ref)
        elif isinstance(ref, RuntimeRef):
            repo._runtime(tx, project, ref)
        else:
            facts.blobs.check(project, ref)
            yield project, ref

    for key, row in tuple(authorization_state(repo, tx).completed.items()):
        if key[0] == "artifact":
            owner = row["project_id"]
            ref = ArtifactRef(**{k: row[k] for k in ("artifact_id", "revision_id", "kind")})
            yield owner, ref
            for blob in facts.artifacts.bindings[ref.revision_id]:
                yield owner, blob
        elif key[0] == "runtime":
            _, owner, kind, identity = key
            yield owner, RuntimeRef(record_id=identity, record_kind=kind)
            for linked in facts.runtimes.references[owner, identity]:
                if isinstance(linked, BlobRef):
                    yield owner, linked
