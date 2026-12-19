"""Model-facing links and private positions are derived from the same frozen tool result."""

from copy import deepcopy

_POSITIONS = ("start", "end", "read_start", "preview_start", "preview_end", "report_start", "report_end")


def without_positions(row):
    return {k: v for k, v in row.items() if k not in _POSITIONS}


def search_view(result, number):
    view = deepcopy(result)
    targets = {}
    by_position = {}

    def link(row, start):
        key = (row["source_id"], start)
        if key not in by_position:
            ref = f"F{number}.{len(targets) + 1}"
            by_position[key] = ref
            targets[ref] = dict(id=key[0], start=start)
        row["ref"] = by_position[key]
        for field in _POSITIONS:
            row.pop(field, None)

    # An inline alias for the same window should reuse the ranked hit's lead-in.
    starts = {
        (hit["source_id"], hit["start"]): hit.get("read_start", hit["start"]) for hit in view.get("hits", ())
    }

    def alias(row):
        link(row, starts.get((row["source_id"], row["start"]), row["start"]))

    for hit in view.get("hits", ()):
        alias(hit)
        for row in hit.get("aliases", ()):
            alias(row)
        for variant in hit.get("variants", ()):
            for version in variant["versions"]:
                link(version, version["context"]["start"])
                version["context"] = without_positions(version["context"])
    for row in view.get("aliases", ()):
        alias(row)
    return view, targets


def page_view(result, page_size):
    field = "passage" if "passage" in result else "material_passage"
    page = result[field]
    view = {
        k: v
        for k, v in result.items()
        if k not in ("next_start", "source_length", "material_length", "length")
    }
    view[field] = without_positions(page)
    if "context" in result:
        view["context"] = [without_positions(row) for row in result["context"]]
    targets = {}
    identity = page.get("source_id") or page.get("material_id")

    def link(action, start, end=None):
        key = f"{page['read_id']}.{action}"
        view[action] = key
        targets[key] = dict(id=identity, start=start)
        if end is not None:
            targets[key]["end"] = end

    if result.get("next_start") is not None:
        link("next", result["next_start"], result.get("read_limit"))
    if field == "passage" and page.get("start") and "read_limit" not in result:
        link("previous", max(0, page["start"] - page_size), page["start"])
    view.pop("read_limit", None)
    return view, targets


def project(name, result, index, page_size):
    if "error" in result:
        return result, {}
    if name == "request_research" and "report_excerpt" in result:
        return dict(result, report_excerpt=without_positions(result["report_excerpt"])), {}
    if name == "search_sources":
        return search_view(result, index + 1)
    if "passage" in result or "material_passage" in result:
        return page_view(result, page_size)
    return result, {}
