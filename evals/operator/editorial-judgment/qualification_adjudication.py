"""Archived Responses request adapter for the operator experiment."""

import json
from copy import deepcopy

from podgen.writing.plan_editing.adjudication import (
    INSTRUCTION,
    VERSION,
    bind_candidates,
    verify_candidates,
)

__all__ = ["VERSION", "adjudication_request", "verify_candidates"]


def adjudication_request(recheck, independent_request, independent_output):
    result = deepcopy(recheck)
    (message,) = result["input"]
    payload = json.loads(message["content"])
    (old_message,) = independent_request["input"]
    blind_input = json.loads(old_message["content"])
    if old_message["role"] != "user" or blind_input != {
        key: value for key, value in payload.items() if key != "revision_check"
    }:
        raise ValueError("independent reading must be on this plan without history")
    candidates = [
        {"id": f"C{index}", "observation": observation}
        for index, observation in enumerate(independent_output["findings"], 1)
    ]
    payload["independent_current_reading"] = candidates
    message["content"] = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    result["instructions"] += "\n\n" + INSTRUCTION
    form = result["text"]["format"]
    form["name"] = "plan_qualification_adjudication_v1"
    form["schema"] = bind_candidates(form["schema"], candidates)
    return result
