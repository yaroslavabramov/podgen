"""The researcher's view of a validated assignment. The manifest keeps the full assignment."""

import json

from podgen.research.instructions import text as research_text


def model_payload(assignment):
    payload = dict(assignment)
    scope = {k: v for k, v in payload.pop("scope").items() if k != "source_mode"}
    if scope:
        payload["scope"] = scope
    if payload.get("main_question") == payload["user_request"]:
        del payload["main_question"]
    return payload


def brief(instructions, payload):
    return research_text("brief", "payload").format(
        instructions=instructions.rstrip(), payload=json.dumps(payload, ensure_ascii=False, indent=2)
    )
