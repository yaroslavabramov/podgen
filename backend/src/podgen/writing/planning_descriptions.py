"""Field descriptions of the planner's response schema, one per field."""

from podgen.writing.prompts.text import text as prompt_text

PLAN = {
    "PlanProposalV9": {
        "main_question": prompt_text("planning", "PlanProposal.main_question"),
        "listener_promise": prompt_text("planning", "PlanProposal.listener_promise"),
        "working_answer": prompt_text("planning", "PlanProposal.working_answer"),
        "route_summary": prompt_text("planning", "PlanProposal.route_summary"),
    },
    "PlanningOpening": {
        "approach": prompt_text("planning", "PlanningOpening.approach"),
        "question_to_open": prompt_text("planning", "PlanningOpening.question_to_open"),
    },
    "PlanningAct": {
        "act_id": prompt_text("planning", "PlanningAct.act_id"),
        "title": prompt_text("planning", "PlanningAct.title"),
        "listener_question": prompt_text("planning", "PlanningAct.listener_question"),
        "intended_change_in_understanding": prompt_text(
            "planning", "PlanningAct.intended_change_in_understanding"
        ),
        "prerequisite_concepts": prompt_text("planning", "PlanningAct.prerequisite_concepts"),
    },
    "PlanningTransitions": {
        "from_previous": prompt_text("planning", "PlanningTransitions.from_previous"),
        "toward_next": prompt_text("planning", "PlanningTransitions.toward_next"),
    },
    "PlanningHostFunction": {
        "speaker_id": prompt_text("planning", "PlanningHostFunction.speaker_id"),
        "contribution": prompt_text("planning", "PlanningHostFunction.contribution"),
        "interaction_guidance": prompt_text("planning", "PlanningHostFunction.interaction_guidance"),
        "speech_register": prompt_text("planning", "PlanningHostFunction.speech_register"),
    },
    "PlanningDurationStrategy": {
        "assumptions": prompt_text("planning", "PlanningDurationStrategy.assumptions"),
        "optional_material": prompt_text("planning", "PlanningDurationStrategy.optional_material"),
    },
    "PlanningFinalMoment": {
        "last_moment": prompt_text("planning", "PlanningFinalMoment.last_moment"),
        "why_end_here": prompt_text("planning", "PlanningFinalMoment.why_end_here"),
        "promises_to_close": prompt_text("planning", "PlanningFinalMoment.promises_to_close"),
    },
}


def describe_plan(schema):
    for definition, fields in PLAN.items():
        for field, description in fields.items():
            schema["$defs"][definition]["properties"][field]["description"] = description
