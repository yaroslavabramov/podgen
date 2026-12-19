"""Contextual ending decisions for story-resolution/4; no new output fields or required technique."""

from podgen.writing.prompts.text import text as prompt_text

WHY = prompt_text("ending", "plan_review.why_end_here")
REVIEW_FIELDS = {
    "listener_answer": (prompt_text("ending", "plan_review.context.listener_answer")),
    "findings": (prompt_text("ending", "plan_review.context.findings")),
}
REQUESTED_CHANGE = prompt_text("ending", "plan_review.requested_change")


def describe(schema, stage):
    if stage in ("plan", "plan-revise"):
        schema["$defs"]["PlanningFinalMoment"]["properties"]["why_end_here"]["description"] = WHY
    elif stage.startswith("plan-review"):
        for field, description in REVIEW_FIELDS.items():
            schema["properties"][field]["description"] = description
        schema["$defs"]["PlanReviewFinding"]["properties"]["requested_change"]["description"] = (
            REQUESTED_CHANGE
        )
