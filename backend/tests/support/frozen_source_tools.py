"""Shared frozen source tools test inputs and helpers."""

from contextlib import nullcontext
from hashlib import sha256
from types import SimpleNamespace as NS


def materials(text="Old card.\nAn ob-\nservation was made after the card ended.\n"):
    digest = sha256(text.encode()).hexdigest()
    spec = NS(key="k", title="Book", purpose="primary", source_path="raw/book", sha256=digest)
    source = NS(source_id="S1", document="k", status="available", title="Book")
    return NS(
        packet=NS(documents=[spec], sections=[], sources=[source]),
        documents=[NS(path=spec.source_path, text=text, sha256=digest)],
        authorize=None,
        read_documents=nullcontext,
    )


def read(corpus, start=0, end=None, alias="E1"):
    return corpus.execute("read_source", dict(source_id="S1", start=start, end=end), read_id=alias)


def search(corpus, query, within=None, offset=0):
    return corpus.execute("search_sources", dict(query=query, within=within, offset=offset), read_id="unused")


def finding(ids):
    return dict(
        priority="important",
        anchors=[],
        support_labels=[],
        observation="Attribution is missing.",
        requested_change="Attribute the estimate.",
        preserve=[],
        source_read_ids=ids,
    )
