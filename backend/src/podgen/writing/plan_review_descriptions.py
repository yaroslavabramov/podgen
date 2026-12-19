"""Plan reviews assess the story a plan permits, not only its factual explanation."""

from podgen.writing.prompts.text import text as prompt_text

PRESERVE_DESCRIPTION = prompt_text("plan-review", "PlanReviewFinding.preserve")


FIELDS = {
    "listener_answer": (prompt_text("plan-review", "listener_answer")),
    "strengths": (prompt_text("plan-review", "strengths")),
    "findings": (prompt_text("plan-review", "findings")),
    "decision_reason": (prompt_text("plan-review", "decision_reason")),
    "decision": (prompt_text("plan-review", "decision")),
}


def describe_plan_review(schema):
    for field, description in FIELDS.items():
        schema["properties"][field]["description"] = description
    definitions = schema["$defs"]
    definitions["PlanReviewStrength"]["properties"]["reason"]["description"] = prompt_text(
        "plan-review", "PlanReviewStrength.reason"
    )
    for field, description in {
        "observation": prompt_text("plan-review", "observation"),
        "requested_change": prompt_text("plan-review", "requested_change"),
        "preserve": PRESERVE_DESCRIPTION,
    }.items():
        definitions["PlanReviewFinding"]["properties"][field]["description"] = description
    properties = schema["properties"]
    schema["properties"] = {
        **{key: value for key, value in properties.items() if key not in ("decision_reason", "decision")},
        "decision_reason": properties["decision_reason"],
        "decision": properties["decision"],
    }
