"""Prepare and check an operator-only revision reading on a frozen pair of plans."""

import json
from copy import deepcopy
from pathlib import Path

from podgen.writing.plan_editing.recheck import (
    VERSION,
    _owned_tasks,
    _schema,
    assignments,
    comparison,
    verify_review,
)

INSTRUCTION = Path(__file__).with_name("recheck-plan-revision.md")
__all__ = ["VERSION", "assignments", "request", "verify_review"]


def request(baseline, *, role, before, after, tasks, prior_review):
    if role not in ("ordinary", "qualifications"):
        raise ValueError(f"unknown reading: {role}")
    result = deepcopy(baseline)
    own = _owned_tasks(tasks, role)
    history = comparison(before, after, tasks, prior_review, role)
    message = result["input"][0]
    if len(result["input"]) != 1 or message["role"] != "user":
        raise ValueError("expected the original first request for this plan")
    if role == "ordinary":
        (block,) = (
            x for x in message["content"] if "candidate_plan" in json.loads(x["text"])
        )
        payload = json.loads(block["text"])
        if payload["candidate_plan"] != after:
            raise ValueError("ordinary request does not contain the revised plan")
    else:
        payload = json.loads(message["content"])
        if payload["plan"] != after["plan"]:
            raise ValueError("qualification request does not contain the revised plan")
    payload["revision_check"] = history
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if role == "ordinary":
        block["text"] = encoded
    else:
        message["content"] = encoded
    result["instructions"] += "\n\n" + INSTRUCTION.read_text().strip()
    form = result["text"]["format"]
    form["schema"] = _schema(form["schema"], role, own)
    form["name"] = "plan_revision_recheck_v1"
    return result
