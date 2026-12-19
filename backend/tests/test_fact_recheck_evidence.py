"""Exact optional H reads and inline fallback under the delta input contract."""

from copy import deepcopy

import pytest

from podgen.runtime.models import reading_view
from podgen.runtime.models.read_navigation import ReadingLinks


def reader(links):
    return ReadingLinks({"context": {"reading_audit": {"reading_links": links}}})


@pytest.mark.parametrize(
    "mode", ["locator", "affected", "several_selectors", "context_only", "renumbered", "long"]
)
def test_retained_h_compaction_has_exact_optional_read_and_preserves_backend(monkeypatch, mode):
    from podgen.runtime.editorial.reading_audit.recheck_evidence import compact
    from tests.support.reading_audit_evidence import catalog

    materials, corpus, root, _, _, journal, index = catalog(monkeypatch)
    from podgen.runtime.editorial.reading_audit.evidence import current_catalog

    value = deepcopy(current_catalog(journal, root, materials, index, corpus)["E1"])
    if mode == "several_selectors":
        value["source_selectors"].append(deepcopy(value["source_selectors"][0]))
    elif mode == "context_only":
        value["source_selectors"][0]["key"] = "context-doc"
        index["context-doc"] = dict(
            index[value["source_selectors"][0]["key"]]
            if value["source_selectors"][0]["key"] in index
            else next(iter(index.values()))
        )
    elif mode == "renumbered":
        # The source alias stored in an old content/locator is not authority for this scope.
        value["content"]["source_id"] = "S999"
    elif mode == "long":
        value["source_selectors"][0].update(start=10, end=20010)
    frozen = deepcopy(value)
    context = dict(
        previous_decisions=[
            dict(
                requires_update=mode == "affected",
                verdict="supported",
                source_refs=[dict(from_review="previous", evidence_id="H1")],
            )
        ],
        previous_evidence=[
            dict(evidence_id="H1", original_id="E1", kind="source_read", content=deepcopy(value["content"]))
        ],
    )
    links = compact(context, dict(H1=value), materials, index)
    result = context["previous_evidence"][0]
    if mode in ("affected", "several_selectors", "context_only"):
        assert result["content"] == value["content"] and "read_source" not in result
    else:
        assert "content" not in result and result["source_id"] == "S1"
        assert result["read_source"] == dict(tool="read_source", ref="H1")
        if mode == "long":
            assert reader(links).resolve("read_source", {"ref": "H1"}, 0)["end"] == 20010
        else:
            action = dict(result["read_source"])
            action.pop("tool")
            read = corpus.execute(
                "read_source",
                reader(links).resolve("read_source", action, 0),
                read_id="E99",
                max_read_chars=9600,
                default_read_chars=9600,
            )
            assert read["passage"]["text"] == value["content"]["text"]
    assert value == frozen


def test_absent_read_source_keeps_full_evidence_even_when_selector_is_unique(monkeypatch):
    from podgen.runtime.editorial.reading_audit.evidence import current_catalog
    from podgen.runtime.editorial.reading_audit.recheck_evidence import compact
    from tests.support.reading_audit_evidence import catalog

    materials, corpus, root, _, _, journal, index = catalog(monkeypatch)
    value = current_catalog(journal, root, materials, index, corpus)["E1"]
    context = dict(
        previous_decisions=[],
        previous_evidence=[
            dict(evidence_id="H1", original_id="E1", kind="source_read", content=value["content"])
        ],
    )
    frozen = deepcopy(context)
    compact(context, dict(H1=value), materials, index, read_source_available=False)
    assert context == frozen


def test_long_optional_read_uses_normal_pagination_to_the_original_range_end():
    from uuid import uuid4

    from podgen.domain.contracts.common import RuntimeRef
    from podgen.runtime.editorial.reading_audit.evidence import snapshots
    from podgen.runtime.editorial.reading_audit.recheck_evidence import compact
    from podgen.writing.source_tools import SourceCorpus
    from tests.support.frozen_source_tools import materials

    raw = "αβγδε " * 5000
    source = materials(raw)
    source.documents[0].ref = RuntimeRef(record_kind="tool_execution", record_id=uuid4())
    index = {row["key"]: row for row in snapshots(source)}
    content = dict(source="Book", source_id="S1", start=10, end=22010, text=raw[10:22010])
    selector = dict(key="k", sha256=index["k"]["sha256"], ref=index["k"]["ref"], start=10, end=22010)
    context = dict(
        previous_decisions=[],
        previous_evidence=[dict(evidence_id="H1", original_id="E1", kind="source_read", content=content)],
    )
    links = reader(compact(context, dict(H1=dict(source_selectors=[selector])), source, index))
    args = dict(context["previous_evidence"][0]["read_source"])
    args.pop("tool")
    corpus = SourceCorpus(source)
    parts = []
    while True:
        turn = len(parts)
        raw = corpus.execute(
            "read_source",
            links.resolve("read_source", args, turn),
            read_id=f"E{turn + 1}",
            max_read_chars=2400,
            default_read_chars=2400,
        )
        page, targets = reading_view.project("read_source", raw, turn, 2400)
        links.remember(dict(turn_index=turn, reading_links=targets))
        parts.append(page["passage"]["text"])
        if "next" not in page:
            break
        args["ref"] = page["next"]
    assert "".join(parts) == content["text"]


def test_unavailable_source_in_current_tool_scope_stays_inline(monkeypatch):
    from types import SimpleNamespace as NS

    from podgen.runtime.editorial.reading_audit.evidence import current_catalog
    from podgen.runtime.editorial.reading_audit.recheck_evidence import compact
    from tests.support.reading_audit_evidence import catalog

    materials, corpus, root, _, _, journal, index = catalog(monkeypatch)
    value = current_catalog(journal, root, materials, index, corpus)["E1"]
    source_key = value["source_selectors"][0]["key"]
    current = NS(
        packet=NS(
            contract="research-editorial-input/1",
            sources=[NS(source_id="S1", document=source_key, status="unavailable")],
        ),
        runtime_admissions=[],
    )
    context = dict(
        previous_decisions=[],
        previous_evidence=[
            dict(evidence_id="H1", original_id="E1", kind="source_read", content=value["content"])
        ],
    )
    compact(context, dict(H1=value), current, index)
    assert context["previous_evidence"][0]["content"] == value["content"]


def test_new_contract_does_not_turn_ambiguous_packet_h_into_a_source_read(monkeypatch):
    from podgen.domain.errors import ContractError
    from podgen.runtime.editorial.reading_audit import evidence
    from podgen.runtime.editorial.reading_audit.lifecycle import _locator
    from tests.support.reading_audit_evidence import catalog

    materials, corpus, root, _, _, journal, index = catalog(monkeypatch)
    value = deepcopy(evidence.current_catalog(journal, root, materials, index, corpus)["B1"])
    value["source_selectors"].append(deepcopy(value["source_selectors"][0]))
    with pytest.raises(ContractError, match="audit_finding_read_ambiguous"):
        _locator(value, materials, index, corpus, require_unique=True)
    assert _locator(value, materials, index, corpus).startswith("S1:")  # Historical replay unchanged.


def test_bounded_recheck_keeps_contested_text_within_budget_and_sends_each_passage_once(monkeypatch):
    import json

    from podgen.runtime.editorial.reading_audit.evidence import current_catalog
    from podgen.runtime.editorial.reading_audit.recheck_evidence import compact
    from tests.support.reading_audit_evidence import catalog

    materials, corpus, root, _, _, journal, index = catalog(monkeypatch)
    value = deepcopy(current_catalog(journal, root, materials, index, corpus)["E1"])
    # H1 and H2 retain the same passage; H3 is another range of the same source.
    other = deepcopy(value)
    other["source_selectors"][0].update(start=0, end=5)
    catalog_ = dict(H1=value, H2=deepcopy(value), H3=other)

    def decision(verdict, alias, update):
        return dict(
            requires_update=update,
            verdict=verdict,
            source_refs=[dict(from_review="previous", evidence_id=alias)],
        )

    def context():
        return dict(
            previous_decisions=[
                decision("supported", "H1", True),
                decision("supported", "H2", True),
                decision("contradicted", "H3", False),
            ],
            previous_evidence=[
                dict(
                    evidence_id=alias, original_id="E1", kind="source_read", content=deepcopy(row["content"])
                )
                for alias, row in catalog_.items()
            ],
        )

    unbounded = context()
    compact(unbounded, catalog_, materials, index)
    assert all("read_source" not in row for row in unbounded["previous_evidence"])

    size = len(json.dumps(unbounded["previous_evidence"][0], ensure_ascii=False))
    roomy = context()
    compact(roomy, catalog_, materials, index, budget=10 * size)
    full = [row["evidence_id"] for row in roomy["previous_evidence"] if "read_source" not in row]
    assert full == ["H1", "H3"]  # the repeated passage goes once, as text; its repeat as a range
    assert roomy["previous_evidence"][1]["read_source"] == dict(tool="read_source", ref="H2")

    tight = context()
    compact(tight, catalog_, materials, index, budget=size)
    full = [row["evidence_id"] for row in tight["previous_evidence"] if "read_source" not in row]
    assert full == ["H3"]  # the contradicted decision's text is kept first
    assert [row["evidence_id"] for row in tight["previous_evidence"]] == ["H1", "H2", "H3"]
