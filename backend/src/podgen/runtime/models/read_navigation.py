"""Resolve only the reading positions issued to this role, including on replay."""

import re

from podgen.domain.source_tools import SEARCH_RANKINGS
from podgen.writing.prompts.text import text as prompt_text

READERS = {
    "read_source": ("S", "source_id"),
    "read_material": ("M", "material_id"),
    "read_research_result": ("X", "result_id"),
}


class ReadingLinks:
    def __init__(self, request):
        audit = (request or {}).get("context", {}).get("reading_audit") or {}
        self._issued = {key: (-1, target) for key, target in audit.get("reading_links", {}).items()}

    def remember(self, data):
        for key, target in data.get("reading_links", {}).items():
            self._issued[key] = (data["turn_index"], target)

    def _target(self, ref, turn):
        issued = self._issued.get(ref)
        return issued[1] if issued and issued[0] < turn else {}

    def resolve(self, name, arguments, turn):
        if name in SEARCH_RANKINGS:
            return dict(arguments, offset=0, ranking=SEARCH_RANKINGS[name])
        if name == "continue_search":
            page = self._target(arguments["ref"], turn).get("search")
            # Journal metadata omits null fields. An absent scope searches all documents.
            return dict(page, within=page.get("within")) if page else None
        if name not in READERS:
            return arguments
        prefix, field = READERS[name]
        ref = arguments["ref"]
        if re.fullmatch(prefix + r"[1-9][0-9]*", ref):
            target = {"id": ref, "start": 0}
        else:
            target = self._target(ref, turn)
            if not target.get("id", "").startswith(prefix):
                return None
        resolved = {field: target["id"], "start": target["start"], "end": target.get("end")}
        if name == "read_material":
            resolved["context"] = arguments["context"]
        return resolved


def unknown_reference(name):
    if name == "continue_search":
        return dict(error="unknown_search_page", next_action=prompt_text("source-tools", "unknown_page"))
    return dict(error="unknown_read_reference", next_action=prompt_text("source-tools", "unknown_read"))
