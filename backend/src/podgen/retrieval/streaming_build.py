"""Bounded source preparation and resumable inference, with disjoint authorization phases."""

from itertools import islice

import numpy as np

from podgen.persistence.source_reading import read_sources

from . import RetrievalUnavailable
from .lexical import language
from .streaming_chunks import prepared_batches

PREPARE_BATCH = 64


def refresh(search):
    sources = iter(search.documents.items())
    while group := list(islice(sources, PREPARE_BATCH)):
        for source_id, doc, code in pending_documents(search.index, group):
            build(search, source_id, doc, code)


def pending_documents(index, group):
    """Restore existing labels before reading text, then share completed work by content."""
    restore = getattr(index, "restore_documents", None)
    ready = restore(group) if restore else set()
    missing = [(key, doc) for key, doc in group if key not in ready]
    if not missing:
        return []
    with read_sources([doc for _, doc in missing], prefetch_all=True):
        documents = [(key, doc, language(doc.text[:16000])) for key, doc in missing]
    prepare = getattr(index, "prepare_documents", None)
    ready = prepare(documents) if prepare else set()
    return [item for item in documents if item[0] not in ready]


def build(search, source_id, doc, code):
    for _ in steps(search, source_id, doc, code):
        pass


def steps(search, source_id, doc, code):
    """Index one document a batch per step. Each batch commits its cursor, so a builder
    closed between steps releases its lock and a later builder resumes from the cursor."""
    with search.index.document(source_id, doc, code) as state:
        if state["completed"]:
            return
        cursor = state["cursor_position"]
        prepared = iter(prepared_batches(doc.text, search.models, search.profile, cursor=cursor))
        while cursor < len(doc.text):
            # Read/tokenize one bounded window and materialize one inference
            # batch. Close its read snapshot before any model computation.
            with read_sources([doc]):
                ranges, following, texts = next(prepared)
            vectors = search.models.embed(texts) if ranges else np.empty((0, 384))
            if (
                vectors.shape != (len(ranges), 384)
                or not np.isfinite(vectors).all()
                or (len(ranges) and not np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-4))
            ):
                raise RetrievalUnavailable("source_search_embedding_shape_mismatch")
            search.index.append_batch(
                source_id, doc, ranges, code, vectors, previous=cursor, cursor=following, texts=texts
            )
            cursor = following
            yield
        if not doc.text:
            search.index.finish_empty(source_id)
