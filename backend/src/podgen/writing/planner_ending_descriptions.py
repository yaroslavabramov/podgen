"""Neutral planner field tasks; the system instruction owns the editorial choice of ending."""

from podgen.writing.prompts.text import text as prompt_text

FIELDS = {
    "last_moment": (prompt_text("ending", "planner.last_moment")),
    "why_end_here": prompt_text("ending", "planner.why_end_here"),
    "promises_to_close": (prompt_text("ending", "planner.promises_to_close")),
}


PLAN_FIELDS = {
    "working_answer": (prompt_text("ending", "planner.working_answer")),
    "route_summary": (prompt_text("ending", "planner.route_summary")),
}


def describe(schema):
    ending = schema["$defs"]["PlanningFinalMoment"]["properties"]
    for name, description in FIELDS.items():
        ending[name]["description"] = description
    proposal = schema["$defs"]["PlanProposalV9"]["properties"]
    for name, description in PLAN_FIELDS.items():
        proposal[name]["description"] = description
