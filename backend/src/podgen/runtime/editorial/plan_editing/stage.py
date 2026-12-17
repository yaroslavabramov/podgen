"""Compile and verify the extra planning responses against the specific bound input."""

from podgen.runtime.requests.compiler import response_request
from podgen.writing.plan_editing import BLIND, JUDGMENT, ORDINARY, POLISH, polish
from podgen.writing.plan_editing.readings import IndependentReading, RecheckedOrdinary, qualify
from podgen.writing.plan_editing.recheck import verify_review, wire_comparison


def request(run_id, stage, profile, language, candidate, instructions, schema, inputs, references, policy):
    payload = {"output_language": language, "plan": candidate["plan"], **inputs}
    if "editorial_notes" in candidate:
        payload["editorial_notes"] = candidate["editorial_notes"]
    history = payload.pop("revision_check", None)
    if references:
        payload = references.translate(payload)
    if history is not None:
        payload["revision_check"] = wire_comparison(history, references)
    return response_request(
        run_id, stage, profile, payload, instructions, schema, messages_tool_policy=policy
    )


def interpret(stage, raw, wire_candidate, inputs):
    """Result is still model-facing here. Persist the complete raw reply separately."""
    if stage in BLIND:
        reading = IndependentReading.model_validate(raw)
        reading.verify(wire_candidate)
        return reading.model_dump(mode="json")
    if stage in JUDGMENT:
        blind = {"findings": [r["observation"] for r in inputs["independent_current_reading"]]}
        tasks = inputs.get("revision_check", {}).get("assignments", [])
        return qualify(raw, wire_candidate, blind, tasks)
    if stage in ORDINARY[1:]:
        return verify_review(
            RecheckedOrdinary.model_validate(raw).model_dump(mode="json"),
            candidate=wire_candidate,
            role="ordinary",
            tasks=inputs["revision_check"]["assignments"],
        )
    if stage == POLISH:
        result = polish.apply(wire_candidate, inputs["authorized_fields"], raw)
        # An honest refusal to make the requested local edit is a completed provider response.
        return result if result is not None else {"complete": False, "reason": raw["reason"]}
    return raw
