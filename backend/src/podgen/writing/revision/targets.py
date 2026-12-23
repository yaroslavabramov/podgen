"""Short IDs identify exact quoted ranges of one server-bound full script."""

from ..roles import WriteOutput
from .assignment import required
from .buffers import deletion_buffer, visible_range
from .contexts import source_contexts


def _anchors(readings, *, required_only=False):
    for origin in ("reader", "fact"):
        review = readings[origin]
        if required_only and not any(required(finding) for finding in review["findings"]):
            continue
        for index, finding in enumerate(review["findings"]):
            if required_only and not required(finding):
                continue
            yield finding["anchors"], f"{origin}.findings.{index}"
        scope = review["revision_scope"]
        if scope["scale"] != "none":
            for index, dependency in enumerate(scope.get("dependent_passages", [])):
                yield dependency["anchors"], f"{origin}.dependent_passages.{index}"


def target_catalog(script, readings, *, require_targets=True, required_only=False, include_context=True):
    ranges = {}
    WriteOutput.model_validate(script)
    for anchors, basis in _anchors(readings, required_only=required_only):
        for anchor in anchors:
            index, quote = anchor["utterance_index"], anchor["quote"]
            if not 0 <= index < len(script["utterances"]) or not quote:
                raise ValueError("revision_target_anchor_invalid")
            text = script["utterances"][index]["text"]
            start = text.find(quote)
            if start < 0:
                raise ValueError("revision_target_quote_mismatch")
            if text.find(quote, start + 1) >= 0:
                raise ValueError("revision_target_quote_ambiguous")
            end = start + len(quote)
            offered = [(start, end, basis)]
            contexts = (
                [(first, last) for first, last in source_contexts(text) if first <= start and end <= last]
                if include_context
                else []
            )
            if contexts:
                first, last = min(contexts, key=lambda span: span[1] - span[0])
                offered.append((first, last, basis + ".context"))
            for first, last, permission in offered:
                first, last = visible_range(text, first, last)
                visible = text[first:last]
                if text.find(visible) != first or text.find(visible, first + 1) >= 0:
                    raise ValueError("revision_target_quote_ambiguous")
                key = (index, first, last)
                ranges.setdefault(key, [])
                if permission not in ranges[key]:
                    ranges[key].append(permission)
    catalog, boundaries = [], {}
    for number, ((index, start, end), basis) in enumerate(sorted(ranges.items()), 1):
        row = script["utterances"][index]
        catalog.append(
            dict(
                target_id=f"T{number}",
                kind="text",
                utterance_index=index,
                start=start,
                end=end,
                speaker=row["speaker"],
                quote=row["text"][start:end],
                delete=deletion_buffer(row["text"], start, end),
                basis=basis,
            )
        )
        for boundary in (index, index + 1):
            boundaries.setdefault(boundary, [])
            boundaries[boundary].extend(item for item in basis if item not in boundaries[boundary])
    catalog.extend(
        dict(target_id=f"B{index}", kind="boundary", before_utterance_index=index, basis=basis)
        for index, basis in sorted(boundaries.items())
    )
    if not catalog and require_targets:
        raise ValueError("targeted_revision_requires_targets")
    return catalog


def dialogue_targets(script):
    """Resolve U and B against the original turn order only when applying the batch."""
    rows = script["utterances"]
    for i, row in enumerate(rows):
        text = row["text"]
        yield dict(
            target_id=f"U{i}",
            kind="text",
            utterance_index=i,
            speaker=row["speaker"],
            start=0,
            end=len(text),
            quote=text,
            delete=deletion_buffer(text, 0, len(text)),
        )
    for i in range(len(rows) + 1):
        yield dict(target_id=f"B{i}", kind="boundary", before_utterance_index=i)


def development_targets(script, catalog, sequences):
    """Offer the rest of the episode for development without widening deletion rights."""
    rows = script["utterances"]
    covered = {i for r in sequences for i in range(r["start"], r["end"])}
    interior = {i for r in sequences for i in range(r["start"] + 1, r["end"])}
    result = [t for t in catalog if t["kind"] == "text" and t["utterance_index"] not in covered]
    for target in result:
        i = target["utterance_index"]
        if target["quote"] == rows[i]["text"].strip():
            covered.add(i)

    # U and B refer to the indexed script. Neither needs another copy of the text.
    for i in range(len(rows)):
        if i not in covered:
            result.append(dict(target_id=f"U{i}", kind="development", utterance_index=i))

    result.extend(
        dict(target_id=f"B{i}", kind="boundary", before_utterance_index=i)
        for i in range(len(rows) + 1)
        if i not in interior
    )
    return result


def model_targets(catalog, *, development=False):
    view = dict(targets=[])
    if development:
        view.update(replace_whole=[], insert_before=[])
    for row in catalog:
        if row["kind"] == "development":
            view["replace_whole"].append(row["target_id"])
        elif development and row["kind"] == "boundary":
            view["insert_before"].append(row["target_id"])
        elif row["kind"] == "boundary":
            view["targets"].append(
                dict(target_id=row["target_id"], before_utterance_index=row["before_utterance_index"])
            )
        else:
            target = dict(
                target_id=row["target_id"], utterance_index=row["utterance_index"], text=row["quote"]
            )
            view["targets"].append(target)
    return view
