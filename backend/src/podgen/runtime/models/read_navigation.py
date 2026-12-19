"""Resolve only the reading positions issued to this role, including on replay."""

import re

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

    def resolve(self, name, arguments, turn):
        if name not in READERS:
            return arguments
        prefix, field = READERS[name]
        ref = arguments["ref"]
        if re.fullmatch(prefix + r"[1-9][0-9]*", ref):
            target = {"id": ref, "start": 0}
        else:
            issued = self._issued.get(ref)
            if not issued or issued[0] >= turn or not issued[1]["id"].startswith(prefix):
                return None
            target = issued[1]
        resolved = {field: target["id"], "start": target["start"], "end": target.get("end")}
        if name == "read_material":
            resolved["context"] = arguments["context"]
        return resolved
