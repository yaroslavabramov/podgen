"""Field contents only; the system instructions own editorial principles and ending choices."""

from podgen.writing.prompts.text import text as prompt_text

PLANNER_ENDING = {
    "last_moment": prompt_text("editorial-input", "planner.last_moment"),
    "why_end_here": prompt_text("editorial-input", "planner.why_end_here"),
    "promises_to_close": prompt_text("editorial-input", "planner.promises_to_close"),
}
PLAN_REVIEW_FIELDS = {
    "listener_answer": prompt_text("editorial-input", "plan_review.listener_answer"),
    "findings": prompt_text("editorial-input", "plan_review.findings"),
}
PLAN_REQUESTED_CHANGE = prompt_text("editorial-input", "plan_review.requested_change")
READER_FIELDS = {
    "listener_answer": prompt_text("editorial-input", "reader.listener_answer"),
    "findings": prompt_text("editorial-input", "reader.findings"),
    "revision_scope": prompt_text("editorial-input", "revision_scope"),
    "strengths": prompt_text("editorial-input", "strengths"),
    "recommendation": prompt_text("editorial-input", "recommendation"),
}
READER_FINDING_FIELDS = {
    "observation": prompt_text("editorial-input", "observation"),
    "requested_change": prompt_text("editorial-input", "requested_change"),
    "preserve": prompt_text("editorial-input", "preserve"),
}


def describe_planning(schema, stage):
    if stage in ("plan", "plan-revise"):
        ending = schema["$defs"]["PlanningFinalMoment"]["properties"]
        for field, description in PLANNER_ENDING.items():
            ending[field]["description"] = description
    elif stage.startswith("plan-review"):
        for field, description in PLAN_REVIEW_FIELDS.items():
            schema["properties"][field]["description"] = description
        schema["$defs"]["PlanReviewFinding"]["properties"]["requested_change"]["description"] = (
            PLAN_REQUESTED_CHANGE
        )


def describe_reader(schema):
    for field, description in READER_FIELDS.items():
        schema["properties"][field]["description"] = description
    for field, description in READER_FINDING_FIELDS.items():
        schema["$defs"]["EditorialFinding"]["properties"][field]["description"] = description
