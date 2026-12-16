"""Bounded source preparation and resumable inference, with disjoint authorization phases."""

from contextlib import contextmanager
from dataclasses import dataclass
from itertools import batched

import numpy as np

from podgen.persistence.source_reading import read_sources

from . import RetrievalUnavailable
from .lexical import language
from .streaming_chunks import prepare_window, windows

PREPARE_BATCH = 64
CLAIM_BATCH = 16
# At most 8 * 16,384 Unicode characters of source windows and 192 vectors per publication.
WINDOW_BATCH = 8
CHUNK_BATCH = 192


@dataclass(frozen=True, slots=True)
class InferenceBatch:
    source_id: str
    doc: object
    language: str
    previous: int
    cursor: int
    ranges: list
    texts: list
    vectors: np.ndarray


def refresh(search):
    for group in batched(search.documents.items(), PREPARE_BATCH):
        pending = pending_documents(search.index, group)
        for documents in _claims(search, pending):
            for _ in _steps(search, documents, incremental=False):
                pass


def _claims(search, pending):
    """A long document must never hold sibling locks for its entire build."""
    width = CLAIM_BATCH if hasattr(search.index, "claim_documents") else 1
    stride = search.profile["tokenization_characters"] - search.profile["tokenization_overlap_characters"]
    group, count = [], 0
    for item in pending:
        cost = max(1, (len(item[1].text) + stride - 1) // stride)
        if group and (len(group) == width or count + cost > 4 * WINDOW_BATCH):
            yield group
            group, count = [], 0
        group.append(item)
        count += cost
    if group:
        yield group


def pending_documents(index, group):
    """Restore existing labels before reading text, then share completed work by content."""
    restore = getattr(index, "restore_documents", None)
    ready = restore(group) if restore else set()
    missing = [(key, doc) for key, doc in group if key not in ready]
    if not missing:
        return []
    with read_sources([doc for _, doc in missing], prefetch_all=True):
        samples = [doc.text[:16000] for _, doc in missing]
    documents = [(key, doc, language(sample)) for (key, doc), sample in zip(missing, samples, strict=True)]
    prepare = getattr(index, "prepare_documents", None)
    ready = prepare(documents) if prepare else set()
    return [item for item in documents if item[0] not in ready]


def steps(search, source_id, doc, code):
    """The background builder can pause after every committed inference batch."""
    yield from _steps(search, [(source_id, doc, code)], incremental=True)


@contextmanager
def _claim(index, documents):
    if hasattr(index, "claim_documents"):
        with index.claim_documents(documents) as states:
            yield states
    else:
        ((key, doc, code),) = documents
        with index.document(key, doc, code) as state:
            yield {key: state}


def _windows(search, documents, states):
    for source_id, doc, code in documents:
        state = states[source_id]
        if state is None or state["completed"]:  # Already covered by a content-identical label.
            continue
        if not doc.text:
            search.index.finish_empty(source_id)
        for bounds in windows(len(doc.text), search.profile, cursor=state["cursor_position"]):
            yield source_id, doc, code, bounds


def _infer(search, work):
    # Materialize only the requested windows. No read snapshot survives tokenization or inference.
    with read_sources([doc for _, doc, _, _ in work], prefetch_all=True):
        values = [doc.text[w.origin : w.stop] for _, doc, _, w in work]
    for (source_id, doc, code, bounds), value in zip(work, values, strict=True):
        cursor = bounds.cursor
        for ranges, following, texts in prepare_window(bounds, value, search.models, search.profile):
            vectors = search.models.embed(texts) if ranges else np.empty((0, 384))
            if (
                vectors.shape != (len(ranges), 384)
                or not np.isfinite(vectors).all()
                or (len(ranges) and not np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-4))
            ):
                raise RetrievalUnavailable("source_search_embedding_shape_mismatch")
            yield InferenceBatch(source_id, doc, code, cursor, following, ranges, texts, vectors)
            cursor = following


def _publish(index, batches):
    if hasattr(index, "append_batches"):
        index.append_batches(batches)
    else:
        for batch in batches:
            index.append_batch(
                batch.source_id,
                batch.doc,
                batch.ranges,
                batch.language,
                batch.vectors,
                previous=batch.previous,
                cursor=batch.cursor,
                texts=batch.texts,
            )


def _steps(search, documents, *, incremental):
    with _claim(search.index, documents) as states:
        for work in batched(_windows(search, documents, states), 1 if incremental else WINDOW_BATCH):
            pending = []
            count = 0
            inferred = _infer(search, work)
            while True:
                try:
                    batch = next(inferred)
                except StopIteration:
                    break
                except Exception:
                    # A failed local model must not discard successfully embedded earlier windows.
                    if pending:
                        _publish(search.index, pending)
                    raise
                pending.append(batch)
                count += len(batch.ranges)
                if incremental or count + search.profile["index_batch_size"] > CHUNK_BATCH:
                    _publish(search.index, pending)
                    pending, count = [], 0
                    yield
            if pending:
                _publish(search.index, pending)
                yield
