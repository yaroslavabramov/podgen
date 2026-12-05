"""Adjudicate an independent current-plan reading with the actual revision history."""

import json
from copy import deepcopy
from typing import Literal

from podgen.writing.roles import FullText, RoleOutput
from pydantic import Field

VERSION = "plan-qualification-adjudication/1"
INSTRUCTION = (
    "The independent_current_reading contains observations made on the complete current plan without "
    "revision history. Treat these as candidates for examination. Judge each against the actual text "
    "and the previous plan, including the role of the field for the listener or writer. Record one "
    "candidate_result per ID: required, optional or dismissed, with your grounds. Link required work "
    "to a zero-based required finding; optional work may link to an optional finding. Independent "
    "observations do not bind your decision. You may identify other consequential issues. Then assess "
    "your previous assignments and give the overall decision under the usual recheck rules."
)


class CandidateResult(RoleOutput):
    candidate_id: FullText
    verdict: Literal["required", "optional", "dismissed"]
    judgment: FullText
    followup_finding: int | None = Field(ge=0)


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
    schema = form["schema"]
    model = CandidateResult.model_json_schema()
    if candidates:
        model["properties"]["candidate_id"]["enum"] = [c["id"] for c in candidates]
    schema["$defs"]["CandidateResult"] = model
    schema["properties"] = {
        "candidate_results": {
            "type": "array",
            "minItems": len(candidates),
            "maxItems": len(candidates),
            "items": {"$ref": "#/$defs/CandidateResult"},
        },
        **schema["properties"],
    }
    schema["required"] = list(schema["properties"])
    return result


def verify_candidates(review, candidate_ids):
    rows = [CandidateResult.model_validate(row) for row in review["candidate_results"]]
    if sorted(r.candidate_id for r in rows) != sorted(candidate_ids):
        raise ValueError("each independent observation needs exactly one judgment")
    for row in rows:
        index = row.followup_finding
        if index is None:
            if row.verdict == "required":
                raise ValueError("missing required finding")
            continue
        if index >= len(review["findings"]) or row.verdict == "dismissed":
            raise ValueError("invalid current finding reference")
        is_required = review["findings"][index]["priority"] in ("important", "blocking")
        if (row.verdict == "required") != is_required:
            raise ValueError("candidate judgment and priority disagree")
