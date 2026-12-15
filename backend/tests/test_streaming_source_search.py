"""Cross old corpus ceilings with bounded batches; qualify the real durable SQL adapter."""

from collections import Counter
from contextlib import contextmanager
from types import SimpleNamespace
from uuid import uuid4

import numpy as np
import pytest

from podgen.persistence.database import one, query
from podgen.retrieval.config import streaming_profile
from podgen.retrieval.streaming import StreamingSearch
from podgen.runtime.evaluation.streaming_search_index import StreamingSearchIndex
from tests.source_search_support import TinyModels
from tests.test_source_search_index import admitted


class CharacterModels(TinyModels):
    largest_window = 0
    largest_batch = 0
    fail_at = None
    batches = 0

    def offsets(self, text):
        self.largest_window = max(self.largest_window, len(text))
        return [(i, i + 1) for i in range(len(text))]

    def embed(self, texts):
        self.batches += 1
        if self.batches == self.fail_at:
            raise RuntimeError("interrupted inference")
        self.largest_batch = max(self.largest_batch, len(texts))
        return super().embed(texts)


class VirtualText:
    def __init__(self, length):
        self.length = length

    def __len__(self):
        return self.length

    def __getitem__(self, key):
        start, stop, step = key.indices(self.length)
        assert stop - start <= 16384  # no full-source tokenization/read
        return "a" * (stop - start)


class CountingIndex:
    def __init__(self):
        self.states, self.count = {}, 0

    def check_access(self):
        pass

    def refresh_dependencies(self):
        self.check_access()

    @contextmanager
    def document(self, source, doc, code):
        yield self.begin_document(source, doc, code)

    def begin_document(self, source, doc, code):
        return self.states.setdefault(source, dict(completed=False, cursor_position=0))

    def append_batch(self, source, doc, ranges, code, vectors, *, previous, cursor, texts=None):
        state = self.states[source]
        assert state["cursor_position"] == previous
        self.count += len(ranges)
        state.update(cursor_position=cursor, completed=cursor == len(doc.text))

    def finish_empty(self, source):
        self.states[source]["completed"] = True


def test_corpus_above_all_three_old_limits_never_materializes_global_chunks_or_vectors():
    docs = {
        f"S{i}": SimpleNamespace(title="Exact document", text=VirtualText(10), digest=f"{i:064x}")
        for i in range(1, 71)
    }
    docs["S71"] = SimpleNamespace(title="Large exact source", text=VirtualText(2500001), digest="f" * 64)
    index, network = CountingIndex(), CharacterModels()
    search = StreamingSearch(docs, {}, streaming_profile(), index=index, network=network)
    assert len(docs) > 64 and sum(len(doc.text) for doc in docs.values()) > 2000000 and index.count > 12000
    assert network.largest_window <= 16384 and network.largest_batch <= 32
    assert not hasattr(search, "chunks") and all(state["completed"] for state in index.states.values())
    emitted = network.embedded
    search.refresh()
    assert network.embedded == emitted


def test_real_sql_batch_resume_publishes_only_complete_documents_and_keeps_result_pages(repo, scope):
    journal, ref = admitted(repo, scope[0])
    run = uuid4()
    index = StreamingSearchIndex(journal, ref, streaming_profile(), run_id=run)
    text = "Exact bacteria source. " * 1000
    doc = SimpleNamespace(title="Record", text=text, digest="a" * 64)
    network = CharacterModels()
    network.fail_at = 2
    with pytest.raises(RuntimeError, match="interrupted inference"):
        StreamingSearch({"S1": doc}, {}, streaming_profile(), index=index, network=network)
    assert not any(index.candidates("bacteria", np.eye(1, 384, dtype=np.float32)[0], {"S1"}, 6).values())
    network.fail_at = None
    search = StreamingSearch({"S1": doc}, {}, streaming_profile(), index=index, network=network)
    first = search.search(SimpleNamespace(query="bacteria", within=None, offset=0, result_version=None))
    assert first["hits"] and first["result_version"]
    emitted = network.embedded
    reopened = StreamingSearch(
        {"S1": doc},
        {},
        streaming_profile(),
        index=StreamingSearchIndex(journal, ref, streaming_profile(), run_id=run),
        network=network,
    )
    assert network.embedded == emitted
    assert (
        reopened.search(
            SimpleNamespace(query="bacteria", within=None, offset=0, result_version=first["result_version"])
        )
        == first
    )
    with repo.database.transaction() as tx:
        row = one(
            tx,
            "SELECT d.chunk_count,(SELECT count(*) FROM source_search_document_chunks c WHERE c.project_id=d.project_id AND c.document_key=d.document_key) AS actual FROM source_search_memberships m JOIN source_search_documents d USING(project_id,document_key) WHERE m.shared_input_record_id=:r",
            r=index.params["r"],
        )
        assert row["chunk_count"] == row["actual"] > 32


def test_added_source_ids_are_isolated_between_runs_sharing_one_frozen_input(repo, scope):
    journal, ref = admitted(repo, scope[0])
    a = StreamingSearchIndex(journal, ref, streaming_profile(), run_id=uuid4())
    b = StreamingSearchIndex(journal, ref, streaming_profile(), run_id=uuid4())
    network = TinyModels()
    first = StreamingSearch(
        {"S63": SimpleNamespace(title="A", text="Alpha document exact.", digest="a" * 64)},
        {},
        streaming_profile(),
        index=a,
        network=network,
    )
    second = StreamingSearch(
        {"S63": SimpleNamespace(title="B", text="Beta independently admitted.", digest="b" * 64)},
        {},
        streaming_profile(),
        index=b,
        network=network,
    )
    assert a.params["r"] != b.params["r"] and a.params["h"] == b.params["h"]
    for search, word, other in ((first, "Alpha", "Beta"), (second, "Beta", "Alpha")):
        result = search.search(SimpleNamespace(query=word, within=None, offset=0, result_version=None))
        assert word in result["hits"][0]["preview"] and other not in result["hits"][0]["preview"]


class TailText(VirtualText):
    needle = " UNIQUE_TERMINAL_RECORD_2026 "

    def __getitem__(self, key):
        start, stop, step = key.indices(self.length)
        assert stop - start <= 16384
        result = "".join("a" if i % 2 == 0 else " " for i in range(start, stop))
        left = self.length - len(self.needle) - 20
        a, b = max(start, left), min(stop, left + len(self.needle))
        if a < b:
            result = result[: a - start] + self.needle[a - left : b - left] + result[b - start :]
        return result


def test_real_sql_search_retrieves_and_pages_a_needle_beyond_every_old_corpus_limit(repo, scope):
    journal, ref = admitted(repo, scope[0])
    index = StreamingSearchIndex(journal, ref, streaming_profile(), run_id=uuid4())
    documents = {
        f"S{i}": SimpleNamespace(title=f"Small record {i}", text=VirtualText(10), digest=f"{i:064x}")
        for i in range(1, 66)
    }
    documents["S66"] = SimpleNamespace(title="Long retained record", text=TailText(2500001), digest="f" * 64)
    search = StreamingSearch(documents, {}, streaming_profile(), index=index, network=CharacterModels())
    with repo.database.transaction() as tx:
        count = one(
            tx,
            "SELECT count(*) AS n FROM source_search_document_chunks c JOIN source_search_memberships m USING(project_id,document_key) WHERE m.shared_input_record_id=:r",
            r=index.params["r"],
        )["n"]
    assert count > 12000
    args = SimpleNamespace(query="UNIQUE_TERMINAL_RECORD_2026", within=None, offset=0, result_version=None)
    first = search.search(args)
    tail = next(hit for hit in first["hits"] if hit["source_id"] == "S66")
    assert tail["start"] > 2000000 and "UNIQUE_TERMINAL_RECORD_2026" in tail["preview"]
    assert (
        first["result_scope"] == "ranked_candidates" and first["returned_candidates"] == first["total_hits"]
    )
    if first["next_offset"] is not None:
        second = search.search(
            SimpleNamespace(
                **(vars(args) | dict(offset=first["next_offset"], result_version=first["result_version"]))
            )
        )
        assert second["hits"] != first["hits"]
    else:
        # The first pageable group need not be the large repeated passage.
        # Qualify the actual full exact-copy group, including every selector.
        grouped = max(first["hits"], key=lambda hit: hit.get("alias_count", 0))
        ranked = search.diagnostics(args)["ranked"]
        all_aliases = next(
            row["aliases"]
            for row in ranked
            if row["source_id"] == grouped["source_id"]
            and row["start"] == grouped["start"]
            and row["end"] == grouped["end"]
        )

        def coordinates(value):
            return value["source_id"], value["start"], value["end"]

        retained = {coordinates(alias) for alias in all_aliases}
        with repo.database.read_transaction() as tx:
            indexed = list(
                query(
                    tx,
                    "SELECT m.source_id,c.start_offset AS start,c.end_offset AS end,c.passage_sha256 FROM source_search_memberships m JOIN source_search_document_chunks c USING(project_id,document_key) WHERE m.project_id=:p AND m.shared_input_record_id=:r AND m.profile_sha256=:h",
                    **index.params,
                ).mappings()
            )
        largest = Counter(row["passage_sha256"] for row in indexed).most_common(1)[0][0]
        expected = {coordinates(row) for row in indexed if row["passage_sha256"] == largest}
        assert len(expected) > 12000 and expected <= retained
        assert retained <= {coordinates(row) for row in indexed}
        assert len(retained) == len(all_aliases) == grouped["alias_count"]
        second = search.search(SimpleNamespace(**grouped["next_alias_page"]["arguments"]))
        assert second["aliases"] and second["aliases"] != grouped["aliases"]
        assert second["alias_count"] == grouped["alias_count"] > 12000
        for alias in second["aliases"]:
            assert 0 <= alias["start"] < alias["end"] <= len(documents[alias["source_id"]].text)
        assert second["aliases"] == all_aliases[2:8]
        final_offset = 2 + ((len(all_aliases) - 3) // 6) * 6
        final = search.search(
            SimpleNamespace(**(grouped["next_alias_page"]["arguments"] | dict(offset=final_offset)))
        )
        assert final["aliases"] == all_aliases[final_offset:] and final["next_offset"] is None
    assert second["result_version"] == first["result_version"]
