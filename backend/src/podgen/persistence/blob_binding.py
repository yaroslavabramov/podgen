"""Resolve the exact artifact, runtime or prepared execution link before releasing bytes."""

from contextlib import contextmanager

from podgen.domain.contracts.common import ArtifactRef
from podgen.domain.errors import AccessDenied

from .read_authorization import checked_node, read_connection, read_operation


def authorize_binding(repo, project, reference, blob, prepared=None):
    if prepared is not None:
        from .execution.text import authorize_text

        return authorize_text(repo, *prepared, project, reference, blob)
    with read_connection(repo) as tx:

        def check():
            from .access_facts import access_facts

            facts = access_facts(repo, tx)
            if isinstance(reference, ArtifactRef):
                row = repo._authorize_artifact(tx, project, reference)
                if (
                    row["project_id"] != project
                    or blob not in facts.artifacts.bindings[reference.revision_id]
                ):
                    raise AccessDenied()
            else:
                from .runtime_reads import require_in_snapshot

                require_in_snapshot(repo, tx, project, (reference,))
                if blob not in facts.runtimes.references[project, reference.record_id]:
                    raise AccessDenied()
            repo._check_blob(tx, project, blob)
            return True

        checked_node(repo, tx, ("blob_binding", project, reference, blob), check)
        return project


@contextmanager
def authorized_blob(repo, project, reference, blob, prepared=None):
    # SQL phase ends before yielding to the object reader. Remote object_io then
    # releases its snapshot; returning bytes always rechecks fresh authorization.
    with read_operation(repo):
        owner = authorize_binding(repo, project, reference, blob, prepared)
        yield owner
        authorize_binding(repo, project, reference, blob, prepared)
