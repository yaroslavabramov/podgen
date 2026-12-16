"""Share an operation-owned authorization scope across local VerifiedText reads."""

from contextlib import ExitStack, contextmanager

from podgen.persistence.read_authorization import read_connection, read_operation
from podgen.persistence.source_access import prefetch_sources
from podgen.persistence.text_source import VerifiedText


@contextmanager
def read_sources(documents, *, prefetch_all=False):
    """Opt into unprepared owner lookups only when every listed text is needed."""
    # Multiple candidate passages or windows can reference the same bound text.
    documents = {id(doc.text): doc for doc in documents}.values()
    repositories = {
        id(doc.text.repo): doc.text.repo for doc in documents if isinstance(doc.text, VerifiedText)
    }
    with ExitStack() as stack:
        for repo in repositories.values():
            stack.enter_context(read_operation(repo))
        groups, unprepared = {}, {}
        for doc in documents:
            text = doc.text
            if not isinstance(text, VerifiedText):
                continue
            if text.prepared is not None:
                store, run_id = text.prepared
                key = (id(store), run_id, text.project)
                groups.setdefault(key, (text.repo, store, []))[2].append((text.reference, text.blob))
            elif prefetch_all and len(documents) > 1:
                unprepared.setdefault((id(text.repo), text.project), set()).add(text.reference)
        from .execution.text import authorize_texts

        for (_, run_id, project), (repo, store, bindings) in groups.items():
            authorize_texts(repo, store, run_id, project, bindings)
        for (key, project), references in unprepared.items():
            if len(references) > 1:
                repo = repositories[key]
                with read_connection(repo) as tx:
                    repo.authorize_project(tx, project)
                    prefetch_sources(repo, tx, project, references)
        yield
