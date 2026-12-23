"""Resolve exact file bindings using the record metadata in the current read snapshot."""

from contextlib import contextmanager

from podgen.domain.contracts.common import ArtifactRef
from podgen.domain.errors import AccessDenied

from .read_authorization import read_connection, read_operation
from .source_access import prefetch_sources


def check_bindings(repo, tx, project, bindings):
    """Load each owner once and check each requested file against that owner's links."""
    bindings = tuple(dict.fromkeys(bindings))
    repo.authorize_project(tx, project)
    if not bindings:
        return
    roots = dict.fromkeys(reference for reference, _ in bindings)
    facts = prefetch_sources(repo, tx, project, roots)
    for reference, blob in bindings:
        if isinstance(reference, ArtifactRef):
            repo._authorize_artifact(tx, project, reference)
            attached = facts.artifacts.bindings[reference.revision_id]
        else:
            repo._runtime(tx, project, reference)
            attached = facts.runtimes.references[project, reference.record_id]
        if blob not in attached:
            raise AccessDenied()
        repo._check_blob(tx, project, blob)


def authorize_binding(repo, project, reference, blob):
    with read_connection(repo) as tx:
        check_bindings(repo, tx, project, [(reference, blob)])
    return project


@contextmanager
def authorized_blob(repo, project, reference, blob):
    # Remote object I/O releases the snapshot. Recheck access on return.
    with read_operation(repo):
        owner = authorize_binding(repo, project, reference, blob)
        yield owner
        authorize_binding(repo, project, reference, blob)
