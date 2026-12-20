"""Advance a solo draft from the exact request and answer of its last paid turn."""

import json

from podgen.domain.errors import ContractError
from podgen.runtime.editorial.turns import request_payload, rows
from podgen.runtime.editorial.workflow import RoleOutputError, unwrap_author_result, validate_output
from podgen.runtime.models.research_resume import retained_turn
from podgen.runtime.requests.cache_layout import content
from podgen.writing.author_plan import section
from podgen.writing.author_reply import MaterialRequest, sectioned


def applies(stage, manifest):
    schema = manifest.get("response_schemas", {}).get(stage, {})
    return stage == "draft" and sectioned(schema)


def restore(journal, root, text):
    """The archived provider reply contains the last section only."""
    saved = {row["turn_index"]: row for row in rows(journal, root)}
    last = retained_turn(journal, saved, minimum=0)
    if last is None or saved[last.index]["response_record_id"] != root["response_record_id"]:
        raise ContractError("draft_section_response_mismatch")
    remaining, result = advance(last.body, text)
    if remaining is not None:
        raise ContractError("draft_section_incomplete")
    return result


def advance(body, text):
    """Return the next commission or one complete author result for normal draft validation.

    Prior paragraphs are part of each durable request. A restart needs only the
    last paid turn, including when that turn also used the research tools.
    """
    first = body["input"][0]
    payload = request_payload(dict(body, input=[first]))
    acts = payload["story"]["acts"]
    scope = payload["current_section"]
    index = next((i for i, act in enumerate(acts) if act["act_id"] == scope["act_id"]), None)
    if index is None or section(acts, index) != scope:
        raise ContractError("draft_section_plan_mismatch")
    previous = payload.get("previous_spoken_text", [])
    if bool(index) != bool(previous):
        raise ContractError("draft_section_prefix_mismatch")
    (speaker,) = payload["assignment"]["speakers"]
    label = speaker["label"]
    try:
        result = unwrap_author_result(text, "draft")
        if isinstance(result, MaterialRequest):
            return None, text
        part = validate_output("draft", result, speaker_labels=[label])
    except RoleOutputError:
        # Leave rejection and its receipt to the same validator as a single response.
        return None, text
    if scope["include_ending"]:
        rows = [dict(speaker=label, text=paragraph) for paragraph in previous]
        rows.extend(part["utterances"])
        return None, json.dumps(dict(result=dict(utterances=rows)), ensure_ascii=False)

    payload["previous_spoken_text"] = [*previous, *(row["text"] for row in part["utterances"])]
    payload["current_section"] = section(acts, index + 1)
    blocks = content(payload, "draft", version=body["metadata"]["podgen_prompt_cache_layout"])
    return [dict(first, content=blocks)], None
