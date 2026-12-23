"""Original selectors, pre-cap copy grouping, guarded unions and versioned alias pages."""

import hashlib
import json
import re
from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace

import numpy as np
import pytest

from podgen.domain.errors import Conflict
from podgen.persistence.database import query
from podgen.retrieval.config import (
    DIVERSE_STREAMING_PROFILE,
    PASSAGE_POLICY,
    STREAMING_PROFILE,
    streaming_profile,
)
from podgen.retrieval.diversity import group
from podgen.retrieval.preview import page
from podgen.retrieval.streaming import StreamingSearch
from podgen.runtime.editorial.search import StreamingSearchIndex
from podgen.writing.research_materials.tool_catalog import searches
from podgen.writing.source_catalog import Source
from tests.source_search_support import TinyModels
from tests.support.source_search_index import admitted


def document(text):
    return Source("Original source", text, hashlib.sha256(text.encode()).hexdigest())


def row(source, start, end):
    return dict(
        source_id=source,
        start=start,
        end=end,
        read_start=max(0, start - 200),
        rank=1,
        aliases=[dict(source_id=source, start=start, end=end)],
    )


def bounds(text, first, last):
    tokens = list(re.finditer(r"\S+", text))
    return tokens[first].start(), tokens[last - 1].end()


@pytest.mark.parametrize("replacement", ["£650", "never", "Jones"])
def test_similar_passages_do_not_suppress_distinct_numbers_negations_or_attribution(replacement):
    original = " ".join(["Background"] * 5 + ["£500", "not", "Smith"] + [f"term{i}" for i in range(100)])
    changed = original.replace({"£650": "£500", "never": "not", "Jones": "Smith"}[replacement], replacement)
    docs = {"S1": document(original), "S2": document(changed)}
    rows = [row("S1", 0, len(original)), row("S2", 0, len(changed))]
    result = group(rows, docs)
    assert len(result) == 1
    output = page(result, docs, "evidence", 0, dict(DIVERSE_STREAMING_PROFILE))
    assert output["hits"][0]["support_relation"] == "overlapping_text_variants"
    versions = output["hits"][0]["variants"][0]["versions"]
    assert [v["text"] for v in versions] == [
        {"£650": "£500", "never": "not", "Jones": "Smith"}[replacement],
        replacement,
    ]
    assert output["hits"][0]["aliases"] == [r["aliases"][0] for r in rows]


@pytest.mark.parametrize("whitespace", [" ", " \n  "])
def test_shifted_windows_merge_only_as_a_lossless_original_union(whitespace):
    words = [f"term{i}" for i in range(420)]
    left = " ".join(words)
    right = whitespace.join(words)
    a, b = bounds(left, 50, 274), bounds(right, 80, 304)
    original = [row("S1", *a), row("S2", *b)]
    docs = {"S1": document(left), "S2": document(right)}
    result = group(original, docs)
    assert len(result) == 1
    merged = result[0]
    assert (merged["start"], merged["end"]) == bounds(left, 50, 304)
    assert merged["aliases"] == [
        dict(source_id="S1", start=a[0], end=a[1]),
        dict(source_id="S2", start=b[0], end=b[1]),
    ]
    assert merged["support_relation"] == "shared_original_text"
    for alias in merged["aliases"]:
        assert docs[alias["source_id"]].text[alias["start"] : alias["end"]]


def test_ordinary_adjacent_windows_keep_their_large_distinct_parts():
    text = " ".join(f"term{i}" for i in range(420))
    result = group(
        [row("S1", *bounds(text, 0, 224)), row("S1", *bounds(text, 192, 416))], {"S1": document(text)}
    )
    assert len(result) == 2


def test_many_aliases_have_bounded_pages_and_preserve_every_original_selector(monkeypatch):
    from podgen.retrieval import alias_pages, preview
    from podgen.runtime.models.read_navigation import ReadingLinks
    from podgen.runtime.models.reading_view import project

    scopes = []
    original = preview.read_sources

    @contextmanager
    def bounded_scope(documents):
        documents = list(documents)
        scopes.append(len(documents))
        with original(documents):
            yield

    monkeypatch.setattr(preview, "read_sources", bounded_scope)
    monkeypatch.setattr(alias_pages, "read_sources", bounded_scope)
    text = "Original evidence passage " * 30
    docs = {f"S{i}": document(text) for i in range(100)}
    aliases = [dict(source_id=key, start=0, end=len(text)) for key in docs]
    rows = [dict(row("S0", 0, len(text)), aliases=aliases, support_relation="shared_original_text")]
    query = dict(query="evidence", within="M2", offset=0)
    version = "private-search-version"
    links = ReadingLinks({})
    seen = []
    for turn in range(len(docs)):
        raw = page(
            rows,
            docs,
            query["query"],
            query["offset"],
            dict(DIVERSE_STREAMING_PROFILE),
            aliases_of=query.get("aliases_of"),
            metadata=dict(result_version=version),
        )
        assert (
            len(json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode())
            <= dict(DIVERSE_STREAMING_PROFILE)["max_response_bytes"]
        )
        view, issued = project(
            "search_sources" if not turn else "continue_search", raw, turn, 9600, search=query
        )
        assert version not in json.dumps(view)
        links.remember(dict(turn_index=turn, reading_links=issued))
        if not turn:
            hit = view["hits"][0]
            assert hit["alias_count"] == 100 and hit["independent_confirmation"] is False
            result = hit
            ref = hit["more_originals"]
        else:
            result = view
            ref = result.get("next_page")
        for alias in result["aliases"]:
            target = links.resolve("read_source", dict(ref=alias["ref"]), turn + 1)
            assert target["source_id"] == alias["source_id"] and target["start"] == 0
            seen.append(alias["source_id"])
        if not ref:
            break
        query = links.resolve("continue_search", dict(ref=ref), turn + 1)
        assert query["within"] == "M2" and query["result_version"] == version
    assert seen == list(docs)
    assert scopes[0] == 2 and max(scopes) <= dict(DIVERSE_STREAMING_PROFILE)["page_hits"]


@pytest.mark.parametrize(
    "addition",
    [
        "(large)",
        "(small)",
        "(not large)",
        "(1865)",
        "(Smith)",
        "(by smith)",
        "(five)",
        "(пять)",
        "(only)",
        "(smith)",
        "(reported)",
    ],
)
def test_every_parenthetical_difference_is_visible_with_both_original_contexts(addition):
    words = [f"term{i}" for i in range(420)]
    left = " ".join(words)
    right = " ".join(words[:120] + [addition] + words[120:])
    docs = {"S1": document(left), "S2": document(right)}
    rows = [row("S1", *bounds(left, 50, 274)), row("S2", *bounds(right, 80, 305))]
    result = group(rows, docs)
    assert len(result) == 1
    merged = result[0]
    assert merged["support_relation"] == "overlapping_text_variants"
    versions = merged["variants"][0]["versions"]
    assert [v["text"] for v in versions] == ["", addition]
    assert {v["source_id"] for v in versions} == {"S1", "S2"}
    for version in versions:
        assert docs[version["source_id"]].text[version["start"] : version["end"]] == version["text"]
        context = version["context"]
        assert docs[version["source_id"]].text[context["start"] : context["end"]] == context["text"]
        assert len(context["text"].split()) > 5
    output = page(result, docs, "term150", 0, dict(DIVERSE_STREAMING_PROFILE))
    assert output["hits"][0]["variants"] == merged["variants"]
    assert output["hits"][0]["independent_confirmation"] is False
    assert output["hits"][0]["aliases"] == [r["aliases"][0] for r in rows]


def test_large_diff_or_many_diffs_keep_original_hits_without_truncation():
    words = [f"term{i}" for i in range(420)]
    left = " ".join(words)
    variants = [
        " ".join(words[:120] + ["x" * 1100] + words[120:]),
        " ".join(word + (" changed" if i in (90, 140, 190) else "") for i, word in enumerate(words)),
    ]
    for right in variants:
        docs = {"S1": document(left), "S2": document(right)}
        result = group([row("S1", *bounds(left, 50, 274)), row("S2", *bounds(right, 80, 305))], docs)
        assert len(result) == 2
        assert not any(r.get("variants") for r in result)


def test_preview_checks_access_for_visible_variant_sources_beyond_inline_aliases(monkeypatch):
    from podgen.retrieval import preview

    docs = {f"S{i}": document("original passage " * 30) for i in range(3)}
    original = preview.read_sources
    scopes = []

    @contextmanager
    def checked(documents):
        documents = list(documents)
        scopes.append(set(id(d) for d in documents))
        with original(documents):
            yield

    monkeypatch.setattr(preview, "read_sources", checked)
    selected = row("S0", 0, len(docs["S0"].text))
    selected.update(
        aliases=[dict(source_id=key, start=0, end=len(doc.text)) for key, doc in docs.items()],
        support_relation="overlapping_text_variants",
        variants=[dict(versions=[dict(source_id="S2", start=0, end=8, text="original")])],
    )
    output = page([selected], docs, "original", 0, dict(DIVERSE_STREAMING_PROFILE))
    assert scopes == [set(id(d) for d in docs.values())]
    assert set(output["sources"]) == set(docs)


def test_grouping_does_not_add_model_arguments():
    def parameters(policy):
        return {
            tool["name"]: tool["parameters"] for tool in searches(policy=policy, reports=True, repeated=False)
        }

    before, after = parameters(None), parameters(PASSAGE_POLICY)
    assert before == after
    assert all(set(schema["required"]) == {"query", "within"} for schema in after.values())


def test_exact_sql_groups_before_every_candidate_cap_and_keeps_all_aliases(repo, scope):
    journal, ref = admitted(repo, scope[0])
    index = StreamingSearchIndex(journal, ref, dict(DIVERSE_STREAMING_PROFILE))
    fragment = "needle precise original evidence. "
    raw = fragment * 100
    first = document(raw)
    second = document("needle different useful evidence £65.")
    punctuation = document("needle precise original evidence!")
    ranges = [(i * len(fragment), (i + 1) * len(fragment)) for i in range(100)]
    vector = np.eye(1, 384, dtype=np.float32)[0]
    index.add_document("S1", first, ranges, "en", np.tile(vector, (100, 1)))
    index.add_document("S2", second, [(0, len(second.text))], "en", np.tile(vector, (1, 1)))
    index.add_document("S3", punctuation, [(0, len(punctuation.text))], "en", np.tile(vector, (1, 1)))
    old = index.candidates("needle", vector, {"S1", "S2", "S3"}, 3)
    new = index.candidates("needle", vector, {"S1", "S2", "S3"}, 3, group_exact=True)
    new["bm25"] = index.keywords("needle", {"S1", "S2", "S3"}, 3, group_exact=True)
    assert all(len(branch) == 3 for branch in new.values())
    assert {c.source_id for c, _ in old["dense"]} == {"S1"}
    for branch in new.values():
        assert {candidate[0].source_id for candidate in branch} == {"S1", "S2", "S3"}
        assert sorted(len(candidate[2]) for candidate in branch) == [1, 1, 100]
        for _, _, aliases in branch:
            assert (
                len(
                    {
                        ({"S1": raw, "S2": second.text, "S3": punctuation.text}[c.source_id])[c.start : c.end]
                        for c in aliases
                    }
                )
                == 1
            )


def test_aliases_use_all_allowed_copies_but_only_matches_break_score_ties(repo, scope):
    journal, ref = admitted(repo, scope[0])
    index = StreamingSearchIndex(journal, ref, dict(DIVERSE_STREAMING_PROFILE))
    high, low = np.eye(2, 384, dtype=np.float32)
    # "the" is a stop word only in S1. Its copy belongs in the lexical
    # aliases, but S3 must tie-break against S2 without S1's lower ID.
    for name, text, language, vector in [
        ("S0", "the!", "simple", high),  # outside the requested scope
        ("S1", "the!", "en", low),
        ("S2", "the.", "simple", high),
        ("S3", "the!", "simple", high),
    ]:
        index.add_document(name, document(text), [(0, len(text))], language, [vector])
    allowed = {"S1", "S2", "S3"}
    branches = index.candidates("the", high, allowed, 2, group_exact=True)
    branches["bm25"] = index.keywords("the", allowed, 2, group_exact=True)
    assert [c.source_id for c, _, _ in branches["bm25"]] == ["S2", "S1"]
    assert [c.source_id for c, _, _ in branches["lexical"]] == ["S2", "S1"]
    assert [c.source_id for c, _, _ in branches["exact"]] == ["S1", "S2"]
    assert [(c.source_id, score) for c, score, _ in branches["dense"]] == [("S1", 1.0), ("S2", 1.0)]
    for branch in branches.values():
        assert {c.source_id: [a.source_id for a in aliases] for c, _, aliases in branch} == {
            "S1": ["S1", "S3"],
            "S2": ["S2"],
        }
    top = index.candidates("the", high, allowed, 1, group_exact=True)
    top["bm25"] = index.keywords("the", allowed, 1, group_exact=True)
    assert all(values == branches[name][:1] for name, values in top.items())


def test_alias_expansion_does_not_rescan_the_document_index(repo, scope, monkeypatch):
    import podgen.runtime.editorial.search as source_search_access

    journal, ref = admitted(repo, scope[0])
    index = StreamingSearchIndex(journal, ref, streaming_profile())
    docs = {f"S{i}": document(f"needle document {i}") for i in range(8)}
    models = TinyModels()
    StreamingSearch(docs, {}, streaming_profile(), index=index, network=models)
    plans = []

    def measure(tx, sql, **params):
        plan = query(tx, "EXPLAIN (ANALYZE, FORMAT JSON) " + sql, **params).scalar_one()[0]["Plan"]
        plans.append(plan)
        return query(tx, sql, **params)

    def nodes(plan):
        yield plan
        for child in plan.get("Plans", []):
            yield from nodes(child)

    monkeypatch.setattr(source_search_access, "query", measure)
    result = index.candidates("needle", models.query("needle"), set(docs), 4, group_exact=True)
    assert all(len(branch) == 4 for branch in result.values())
    assert len(plans) == 1
    for plan in plans:
        # Accept a single scan or a lookup per permitted document.
        (scan,) = (n for n in nodes(plan) if n.get("Relation Name") == "source_search_document_chunks")
        assert 0 < scan["Actual Loops"] <= len(docs)
        for node in nodes(plan):
            if "CTE Name" in node and node["Actual Rows"] >= len(docs):
                assert node["Actual Loops"] == 1


def test_policy_switch_reuses_vectors_and_rejects_cross_policy_result_versions(repo, scope):
    journal, ref = admitted(repo, scope[0])
    network = TinyModels()
    docs = {"S1": document("Original needle evidence. " * 80)}
    old = StreamingSearch(
        docs,
        {},
        deepcopy(STREAMING_PROFILE),
        index=StreamingSearchIndex(journal, ref, deepcopy(STREAMING_PROFILE)),
        network=network,
    )
    args = SimpleNamespace(query="needle", within=None, offset=0, result_version=None)
    old_page = old.search(args)
    emitted = network.embedded
    new = StreamingSearch(
        docs,
        {},
        streaming_profile(),
        index=StreamingSearchIndex(journal, ref, streaming_profile()),
        network=network,
    )
    assert network.embedded == emitted
    new_page = new.search(args)
    assert new_page["result_version"] != old_page["result_version"]
    for search, foreign in ((old, new_page), (new, old_page)):
        with pytest.raises(Conflict, match="source_search_result_version_mismatch"):
            search.search(SimpleNamespace(**dict(vars(args), result_version=foreign["result_version"])))
    assert (
        old.search(SimpleNamespace(**dict(vars(args), result_version=old_page["result_version"]))) == old_page
    )


def test_new_passages_always_have_original_content_fingerprints(repo, scope):
    from sqlalchemy.exc import IntegrityError

    journal, ref = admitted(repo, scope[0])
    index = StreamingSearchIndex(journal, ref, dict(DIVERSE_STREAMING_PROFILE))
    doc = document("needle precise original evidence")
    vector = np.eye(1, 384, dtype=np.float32)
    index.add_document("S1", doc, [(0, len(doc.text))], "en", vector)
    with repo.database.transaction() as tx:
        assert (
            query(
                tx, "SELECT passage_sha256 FROM source_search_document_chunks WHERE project_id=:p", p=scope[0]
            ).scalar_one()
            == doc.digest
        )
    with pytest.raises(IntegrityError), repo.database.transaction() as tx:
        query(
            tx, "UPDATE source_search_document_chunks SET passage_sha256=NULL WHERE project_id=:p", p=scope[0]
        )
