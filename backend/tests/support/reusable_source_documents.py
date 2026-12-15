"""Shared reusable source documents test inputs and helpers."""

from hashlib import sha256
from types import SimpleNamespace
from uuid import uuid4

from podgen.persistence.database import one
from podgen.retrieval.config import streaming_profile
from podgen.retrieval.streaming import StreamingSearch
from podgen.runtime.evaluation.streaming_search_index import StreamingSearchIndex


def document(text):
    return SimpleNamespace(title="Retained original", text=text, digest=sha256(text.encode()).hexdigest())


def build(journal, ref, documents, network, *, run_id=None, profile=None):
    profile = profile or streaming_profile()
    index = StreamingSearchIndex(journal, ref, profile, run_id=run_id or uuid4())
    return StreamingSearch(documents, {}, profile, index=index, network=network)


def search_args(query="bacteria", **changes):
    return SimpleNamespace(query=query, within=None, offset=0, result_version=None, **changes)


def table_count(repo, project, table):
    with repo.database.transaction() as tx:
        return one(tx, f"SELECT count(*) AS n FROM {table} WHERE project_id=:p", p=project)["n"]
