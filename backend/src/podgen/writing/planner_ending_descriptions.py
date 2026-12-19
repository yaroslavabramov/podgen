"""Neutral planner field tasks; the system instruction owns the editorial choice of ending."""

from podgen.writing.prompts.text import text as prompt_text

PLAN_FIELDS = {
    "working_answer": (prompt_text("ending", "planner.working_answer")),
    "route_summary": (prompt_text("ending", "planner.route_summary")),
}


def describe(schema):
    proposal = schema["$defs"]["PlanProposalV9"]["properties"]
    for name, description in PLAN_FIELDS.items():
        proposal[name]["description"] = description
