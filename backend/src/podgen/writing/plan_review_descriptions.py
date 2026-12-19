"""Plan reviews assess the story a plan permits, not only its factual explanation."""

from podgen.writing.prompts.text import text as prompt_text


def describe_plan_review(schema):
    properties = schema["properties"]
    for field in ("listener_answer", "duration_note", "decision_reason"):
        properties[field]["description"] = prompt_text("plan-review", field)
    definitions = schema["$defs"]
    for model, fields in (
        ("PlanReviewStrength", ("reason",)),
        ("PlanReviewFinding", ("priority", "observation", "requested_change", "preserve")),
    ):
        for field in fields:
            definitions[model]["properties"][field]["description"] = prompt_text(
                "plan-review", f"{model}.{field}"
            )
    schema["properties"] = {
        **{key: value for key, value in properties.items() if key not in ("decision_reason", "decision")},
        "decision_reason": properties["decision_reason"],
        "decision": properties["decision"],
    }
