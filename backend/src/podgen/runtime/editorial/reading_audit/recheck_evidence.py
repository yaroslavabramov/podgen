"""Compact retained evidence only when its exact current read_source path is unambiguous.

project() has already authenticated every selector and full retained text. This
projection does not reopen those bytes, infer a source from a title, or change the
backend evidence catalog used for admission and replay.
"""

import json

from .evidence import available_snapshots


def compact(view, catalog, materials, snapshot_index, *, read_source_available=True, budget=None):
    """Replace retained text with a link only when its source range is unambiguous.

    Without a budget, text behind a decision under review stays in full. With one, such text
    is kept in full within the budget, contradicted and unsupported decisions first. Link
    repeated passages and keep their exact ranges in the private binding.
    """
    if not read_source_available:
        return {}
    if getattr(materials.packet, "contract", None) == "research-editorial-input/1":
        readable = {
            row.document: row.source_id
            for row in materials.packet.sources
            if row.document and row.status in ("available", "partial")
        }
    else:
        readable = {
            row.key: f"S{i}"
            for i, row in enumerate(
                (doc for doc in materials.packet.documents if doc.purpose == "primary"), 1
            )
        }
    readable.update(
        {
            "admission:" + row.source_id: row.source_id
            for row in getattr(materials, "runtime_admissions", ())
            if row.catalog.get("kind") != "research_report"
        }
    )
    available = available_snapshots(materials, snapshot_index)
    needed = {
        ref["evidence_id"]
        for row in view["previous_decisions"]
        if row["requires_update"] or row["verdict"] != "supported"
        for ref in row["source_refs"]
        if ref["from_review"] == "previous"
    }

    links = {}

    def reference(row, selector, source_id):
        alias = row["evidence_id"]
        links[alias] = dict(id=source_id, start=selector["start"], end=selector["end"])
        return dict(
            evidence_id=row["evidence_id"],
            original_id=row["original_id"],
            kind=row["kind"],
            source=row["content"]["source"],
            source_id=source_id,
            read_source=dict(tool="read_source", ref=alias),
        )

    def readable_range(row):
        selectors = catalog[row["evidence_id"]]["source_selectors"]
        if len(selectors) != 1:
            return None
        selector = selectors[0]
        source_id = readable.get(selector["key"])
        source = available.get(selector["key"])
        if (
            source_id is None
            or source is None
            or any(source[key] != selector[key] for key in ("sha256", "ref"))
        ):
            return None
        return selector, source_id

    rows = view["previous_evidence"]
    ranges = [readable_range(row) for row in rows]
    full = set()
    if budget is not None:
        contested = {
            ref["evidence_id"]
            for row in view["previous_decisions"]
            if row["verdict"] != "supported"
            for ref in row["source_refs"]
            if ref["from_review"] == "previous"
        }
        candidates = sorted(
            (
                (row["evidence_id"] not in contested, index)
                for index, row in enumerate(rows)
                if row["evidence_id"] in needed and ranges[index] is not None
            )
        )
        sent, used = set(), 0
        for _, index in candidates:
            selector, source_id = ranges[index]
            passage = (source_id, selector["sha256"], selector["start"], selector["end"])
            size = len(json.dumps(rows[index], ensure_ascii=False))
            if passage in sent or used + size > budget:
                continue
            sent.add(passage)
            used += size
            full.add(index)
    result = []
    for index, row in enumerate(rows):
        if ranges[index] is None or index in full or budget is None and row["evidence_id"] in needed:
            result.append(row)
        else:
            result.append(reference(row, *ranges[index]))
    view["previous_evidence"] = result
    return links
