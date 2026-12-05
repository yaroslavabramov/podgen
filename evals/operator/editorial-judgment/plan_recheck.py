"""Prepare and check an operator-only revision reading on a frozen pair of plans."""

import json
from copy import deepcopy
from pathlib import Path

from podgen.writing.planning_roles import _validate_target
from podgen.writing.revision.assignment import required
from podgen.writing.revision.verification import AssignmentResult, bind_assignments

VERSION = "plan-revision-recheck/1"
INSTRUCTION = Path(__file__).with_name("recheck-plan-revision.md")
ORIGINS = [
    "unresolved_assignment",
    "introduced_or_regression",
    "context_or_evidence_changed",
    "previously_present",
]


def _previous_values(before, after, path):
    if before == after:
        return
    if isinstance(before, dict) and isinstance(after, dict) and before.keys() == after.keys():
        for key, value in before.items():
            token = key.replace("~", "~0").replace("/", "~1")
            yield from _previous_values(value, after[key], f"{path}/{token}")
    elif isinstance(before, list) and isinstance(after, list) and len(before) == len(after):
        for index, (old, new) in enumerate(zip(before, after, strict=True)):
            yield from _previous_values(old, new, f"{path}/{index}")
    else:
        # A structural edit retains the entire previous container, including deleted values.
        yield {"path": path, "previous": before}


def assignments(delivered, ordinary, qualifications):
    """Prove the reading-to-task mapping against the actual planner input."""
    usual = ordinary["findings"]
    extra = qualifications["findings"]
    if len(delivered) != len(usual) + len(extra) or delivered[: len(usual)] != usual:
        raise ValueError("ordinary findings differ from the planner assignment")
    for note, task in zip(extra, delivered[len(usual) :], strict=True):
        if any(task[key] != value for key, value in note.items()):
            raise ValueError("qualification findings differ from the planner assignment")
    return [
        {"id": f"{prefix}{index}", "reading": role, "task": task}
        for prefix, role, tasks in (
            ("G", "ordinary", delivered[: len(usual)]),
            ("Q", "qualifications", delivered[len(usual) :]),
        )
        for index, task in enumerate(tasks, 1)
    ]


def _owned_tasks(tasks, role):
    return [t for t in tasks if t["reading"] == role and required(t["task"])]


def _schema(original, role, own):
    schema = deepcopy(original)
    properties = schema["properties"]
    definitions = schema.setdefault("$defs", {})
    definitions["AssignmentResult"] = AssignmentResult.model_json_schema()
    if role == "ordinary":
        ref = properties["findings"]["items"]["$ref"]
        finding = definitions[ref.removeprefix("#/$defs/")]
    else:
        finding = properties["findings"]["items"]
        finding["properties"]["priority"] = {"type": "string", "enum": ["important", "optional"]}
        finding["required"].append("priority")
        properties["decision"] = {"type": "string", "enum": ["accept", "revise"]}
    finding["properties"]["origin"] = {"type": "string", "enum": ORIGINS}
    finding["required"].append("origin")
    schema["properties"] = {
        "assignment_results": {"type": "array", "items": {"$ref": "#/$defs/AssignmentResult"}},
        **properties,
    }
    schema["required"] = list(schema["properties"])
    return bind_assignments(schema, {"assignments": own})


def request(baseline, *, role, before, after, tasks, prior_review):
    if role not in ("ordinary", "qualifications"):
        raise ValueError(f"unknown reading: {role}")
    result = deepcopy(baseline)
    own = _owned_tasks(tasks, role)
    history = {
        "assignments": tasks,
        "your_assignment_ids": [task["id"] for task in own],
        "previous_values": list(_previous_values(before["plan"], after["plan"], "/plan")),
    }
    prior_verdict = {k: v for k, v in prior_review.items() if k != "findings"}
    if prior_verdict:
        history["your_previous_assessment"] = prior_verdict
    message = result["input"][0]
    if len(result["input"]) != 1 or message["role"] != "user":
        raise ValueError("expected the original first request for this plan")
    if role == "ordinary":
        (block,) = (x for x in message["content"] if "candidate_plan" in json.loads(x["text"]))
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


def verify_review(review, *, candidate, role, tasks):
    """Validate references and consistency. The semantic verdict belongs to the editor."""
    result = deepcopy(review)
    assigned = [t["id"] for t in _owned_tasks(tasks, role)]
    judgments = [AssignmentResult.model_validate(row) for row in result.pop("assignment_results")]
    if sorted(row.assignment_id for row in judgments) != sorted(assigned):
        raise ValueError("each prior assignment needs exactly one disposition")
    findings = result["findings"]
    required_indices = {i for i, finding in enumerate(findings) if required(finding)}
    open_indices = set()
    for row in judgments:
        index = row.followup_finding
        if row.outcome == "still_open":
            if index not in required_indices or findings[index]["origin"] != "unresolved_assignment":
                raise ValueError("an open task must link to its required finding")
            open_indices.add(index)
        elif index is not None:
            raise ValueError("a resolved task cannot link to a follow-up")
    for index, finding in enumerate(findings):
        origin = finding.pop("origin")
        if origin not in ORIGINS or (origin == "unresolved_assignment" and index not in open_indices):
            raise ValueError("current finding has an unbound origin")
        if not finding["targets"]:
            raise ValueError("current finding needs a location")
        for target in finding["targets"]:
            _validate_target(candidate, target)
    if result["decision"] != "needs_research" and (result["decision"] == "revise") != bool(required_indices):
        raise ValueError("decision disagrees with required work")
    return result
