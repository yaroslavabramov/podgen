"""Share an operation-owned authorization scope across local VerifiedText reads."""

from contextlib import ExitStack, contextmanager

from podgen.persistence.blob_binding import check_bindings
from podgen.persistence.read_authorization import read_connection, read_operation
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
        groups = {}
        for doc in documents:
            text = doc.text
            if isinstance(text, VerifiedText) and (text.prepared is not None or prefetch_all):
                groups.setdefault((id(text.repo), text.project), []).append((text.reference, text.blob))
        for (key, project), bindings in groups.items():
            repo = repositories[key]
            with read_connection(repo) as tx:
                check_bindings(repo, tx, project, bindings)
        yield
