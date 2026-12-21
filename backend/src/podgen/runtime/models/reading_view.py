"""Model-facing links and private positions are derived from the same frozen tool result."""

from copy import deepcopy

from podgen.domain.source_tools import SEARCH_ACTIONS
from podgen.writing.research_materials.views import source_entry

_POSITIONS = ("start", "end", "read_start", "preview_start", "preview_end", "report_start", "report_end")


def without_positions(row):
    return {k: v for k, v in row.items() if k not in _POSITIONS}


def search_view(result, number, search):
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
        primary = dict(source_id=hit["source_id"], ref=hit["ref"])
        if hit.get("alias_count", 1) == 1 and hit.get("aliases") == [primary]:
            del hit["aliases"]
            hit.pop("alias_count", None)
        for variant in hit.get("variants", ()):
            for version in variant["versions"]:
                link(version, version["context"]["start"])
                version["context"] = without_positions(version["context"])
    for row in view.get("aliases", ()):
        alias(row)
    _search_pages(view, targets, number, search)
    return view, targets


def _search_pages(view, targets, number, search):
    version = view.pop("result_version", None)
    for field in ("retrieval_policy", "result_scope", "returned_candidates", "aliases_of"):
        view.pop(field, None)

    def issue(ref, **position):
        # Replay already has the original bindings. Recreate only the visible links.
        if search is not None:
            page = dict(search, **position)
            if version is not None:
                page["result_version"] = version
            targets[ref] = dict(search=page)
        return ref

    offset = view.pop("next_offset", None)
    if offset is not None:
        view["next_page"] = issue(f"Q{number}", offset=offset)
    for i, hit in enumerate(view.get("hits", ()), 1):
        if position := hit.pop("next_alias_page", None):
            hit["more_originals"] = issue(f"Q{number}.{i}", **position)


def page_view(result, page_size):
    field = "passage" if "passage" in result else "material_passage"
    page = result[field]
    view = {
        k: v
        for k, v in result.items()
        if k not in ("next_start", "source_length", "material_length", "length", "context")
    }
    view[field] = without_positions(page)
    if result.get("context"):
        view["context"] = [without_positions(row) for row in result["context"]]
    if field == "material_passage":
        if "sources" in result:
            view["sources"] = [source_entry(row) for row in result["sources"]]
        title = page.get("title")
        if title and page["text"].partition("\n")[0].lstrip("# ").strip() == title:
            del view[field]["title"]
        for key in ("previous_material", "next_material"):
            if view.get(key) is None:
                view.pop(key, None)
    targets = {}
    identity = page.get("source_id") or page.get("material_id")

    # A checkpoint may leave only the receipt. Bind it in the same turn-scoped
    # link table as search hits so reopening still goes through the reader.
    if "start" in page and "end" in page:
        target = dict(id=identity, start=page["start"])
        if result.get("next_start") is None:
            target["end"] = page["end"]
        elif "read_limit" in result:
            target["end"] = result["read_limit"]
        targets[page["read_id"]] = target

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


def project(name, result, index, page_size, *, search=None):
    if "error" in result:
        return result, {}
    if name == "request_research" and "report_excerpt" in result:
        return dict(result, report_excerpt=without_positions(result["report_excerpt"])), {}
    if name in SEARCH_ACTIONS:
        return search_view(result, index + 1, search)
    if name in ("list_sources", "list_research_sources"):
        return dict(result, sources=[source_entry(row) for row in result["sources"]]), {}
    if "passage" in result or "material_passage" in result:
        return page_view(result, page_size)
    return result, {}
