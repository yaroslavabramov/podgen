"""Apply an operator copyedit to a saved plan. The source artifact stays immutable."""

import argparse
import json
from collections import defaultdict
from copy import deepcopy
from pathlib import Path

from podgen.writing.revision.buffers import deletion_buffer, normalize_edits, replacement_separator_check

SCENE_PROSE = {
    "development",
    "approach",
    "intended_change_in_understanding",
    "transitions",
    "from_previous",
    "toward_next",
    "prerequisite_concepts",
    "promises_opened",
    "promises_addressed",
    "last_moment",
    "why_end_here",
    "answer_to_deliver",
    "promises_to_close",
}


def editable_fields(plan):
    def strings(value, path):
        if isinstance(value, str):
            yield path, value
        elif isinstance(value, dict):
            for key, child in value.items():
                if key in SCENE_PROSE:
                    yield from strings(child, f"{path}/{key}")
        elif isinstance(value, list):
            for index, child in enumerate(value):
                yield from strings(child, f"{path}/{index}")

    for key in ("working_answer", "route_summary", "opening", "acts", "ending"):
        yield from strings(plan.get(key), f"/plan/{key}")


def apply_copyedit(candidate, edits):
    fields = dict(editable_fields(candidate["plan"]))
    changes = defaultdict(list)
    for edit in edits:
        path, before, after = (edit[key] for key in ("path", "before", "after"))
        if not all(isinstance(item, str) for item in (path, before, after)):
            raise ValueError("An edit requires a string path, original passage and replacement")
        # Editors can address the supplied plan object or its containing request.
        if path.startswith("/") and not path.startswith("/plan/"):
            path = "/plan" + path
        if path not in fields:
            raise ValueError(f"Outside editable plan prose: {path}")
        original = fields[path]
        start = original.find(before)
        if not before.strip() or start < 0 or original.find(before, start + 1) >= 0:
            raise ValueError(f"Original passage does not identify one location: {path}, {before!r}")
        end = start + len(before)
        if after:
            replacement_separator_check(original, start, end, after)
        else:
            buffered = deletion_buffer(original, start, end)
            start, end = buffered["start"], buffered["end"]
        changes[path].append((start, end, after))

    result = deepcopy(candidate)
    for path, spans in changes.items():
        value = fields[path]
        for start, end, after in reversed(normalize_edits(value, spans)):
            value = value[:start] + after + value[end:]
        if not value.strip():
            raise ValueError(f"Edit empties a plan field: {path}")
        parts = path.removeprefix("/").split("/")
        parent = result
        for part in parts[:-1]:
            parent = parent[int(part) if isinstance(parent, list) else part]
        key = parts[-1]
        parent[int(key) if isinstance(parent, list) else key] = value
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("candidate", "edits", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    source = json.loads(args.candidate.read_text())
    changes = json.loads(args.edits.read_text())["edits"]
    result = apply_copyedit(source.get("output", source), changes)
    with args.output.open("x") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
