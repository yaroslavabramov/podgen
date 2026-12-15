"""The search page is a locator. Only read_source grants evidence receipts."""

import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from types import SimpleNamespace

import pytest

from podgen.domain.errors import ContractError
from podgen.retrieval.config import DIVERSE_STREAMING_PROFILE, storage_profile, streaming_profile, validate
from podgen.retrieval.preview import page


def render(texts, *, offset=0, profile=None):
    docs = {f"S{i}": SimpleNamespace(title=f"Source {i}", text=key) for i, key in enumerate(texts, 1)}
    rows = [dict(source_id=key, start=1200, end=len(doc.text), read_start=1000) for key, doc in docs.items()]
    return page(rows, docs, "station communications", offset, profile or streaming_profile())


def test_keep_late_hits_and_context_even_when_the_longest_term_is_incidental():
    prefix = " " * 300 + "Newfoundland " + " " * 887
    text = prefix + "The station closed. " + "x" * 620 + " communications resumed in July."
    docs = [prefix + "Other sources. " * 60] * 4 + [text, prefix + "Another source."]
    old = render(docs, profile=DIVERSE_STREAMING_PROFILE)
    assert "station closed" not in old["hits"][4]["preview"]
    assert old["hits"][4]["read_start"] == 1000
    with ThreadPoolExecutor(max_workers=3) as executor:
        pages = list(executor.map(render, [docs] * 6))
    assert all(result == pages[0] for result in pages)
    result = pages[0]
    assert len(result["hits"]) == 6 and result["next_offset"] is None
    hit = result["hits"][4]
    assert hit["preview"] == text[1200:] == text[hit["preview_start"] : hit["preview_end"]]
    assert "Newfoundland" in text[hit["read_start"] : hit["end"]]
    assert old == render(docs, profile=DIVERSE_STREAMING_PROFILE)


def test_pagination_accounts_for_utf8_and_keeps_oversized_windows_addressable():
    docs = [
        " " * 1200 + ("界" * 1100 if i != 3 else "station" + " " * 15000 + "communications") for i in range(8)
    ]
    offset = 0
    seen = []
    while offset is not None:
        result = render(docs, offset=offset)
        assert len(json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode()) <= 12288
        assert result["hits"]
        assert set(result["sources"]) == {hit["source_id"] for hit in result["hits"]}
        for hit in result["hits"]:
            text = docs[len(seen)]
            seen.append(hit["source_id"])
            assert hit["preview"] == text[hit["preview_start"] : hit["preview_end"]]
            assert hit["end"] == len(text)
            if hit["source_id"] == "S4":
                assert len(hit["preview"]) <= 280 and "communications" in hit["preview"]
        offset = result["next_offset"]
        assert offset is None or offset == len(seen)
    assert seen == [f"S{i}" for i in range(1, 9)]


def test_display_changes_reuse_storage_and_reject_unpublished_profiles():
    old = deepcopy(DIVERSE_STREAMING_PROFILE)
    current = streaming_profile()
    assert validate(old) == old != validate(current)
    assert storage_profile(old) == storage_profile(current)
    with pytest.raises(ContractError):
        validate(dict(current, read_lead_characters=1025))
