"""Research paging preserves complete sections within the read budget."""

from types import SimpleNamespace

import pytest

from podgen.domain.errors import ContractError
from podgen.runtime.requests.source_tool_contract import create, from_manifest
from podgen.writing.source_tools import SourceCorpus
from tests.support.frozen_source_tools import materials as source_materials


def test_read_source_default_is_explicitly_pinned_not_inferred_from_maximum():
    text = "ёx" * 8000
    corpus = SourceCorpus(source_materials(text))
    args = dict(source_id="S1", start=0, end=None)
    old = corpus.execute("read_source", args, read_id="E1", max_read_chars=9600)
    new = corpus.execute("read_source", args, read_id="E1", max_read_chars=9600, default_read_chars=9600)
    assert old["passage"]["text"] == text[:2400] and old["next_start"] == 2400
    assert new["passage"]["text"] == text[:9600] and new["next_start"] == 9600
    last = corpus.execute(
        "read_source",
        dict(args, start=new["next_start"]),
        read_id="E2",
        max_read_chars=9600,
        default_read_chars=9600,
    )
    assert new["passage"]["text"] + last["passage"]["text"] == text


def test_research_pages_use_the_full_read_budget():
    new = create(
        SimpleNamespace(name="production/1"),
        SimpleNamespace(packet=SimpleNamespace(contract="research-editorial-input/1")),
    )
    assert new["default_read_chars"] == new["max_read_chars"] == 9600
    with pytest.raises(ContractError):
        from_manifest(
            dict(behavior_profile="production/1", source_tool_contract=dict(new, default_read_chars=2400))
        )


def test_five_sections_fit_five_full_pages_and_eleven_short_pages():
    from podgen.research.materials.sections import partition
    from podgen.writing.research_materials.tools import read

    text = "".join(
        f"## Section {i}\n" + "ё" * length + "\n" for i, length in enumerate([5000, 3000, 3000, 3000, 3000])
    )
    sections = {f"M{i}": section for i, section in enumerate(partition(text), 1)}
    corpus = SimpleNamespace(research_sections=sections, research_texts={"report": text}, research_sources={})
    counts = []
    for default in (2400, 9600):
        calls = 0
        for alias in sections:
            cursor, parts = 0, []
            while cursor is not None:
                result = read(
                    corpus,
                    dict(material_id=alias, start=cursor, end=None, context=True),
                    read_id="E1",
                    max_read_chars=9600,
                    default_read_chars=default,
                )
                parts.append(result["material_passage"]["text"])
                assert len(parts[-1]) + sum(len(piece["text"]) for piece in result["context"]) <= 9600
                cursor = result["next_start"]
                calls += 1
            section = sections[alias]
            assert "".join(parts) == text[section.start : section.end]
        counts.append(calls)
    assert counts == [11, 5]
