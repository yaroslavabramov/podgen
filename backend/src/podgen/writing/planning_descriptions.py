"""V6 planning field tasks; persisted contracts and earlier schema text stay unchanged."""

from podgen.writing.prompts.text import text as prompt_text

STORY_DESCRIPTIONS = {
    "PlanProposal": {
        "listener_promise": prompt_text("planning", "PlanProposal.listener_promise-2"),
        "working_answer": prompt_text("planning", "PlanProposal.working_answer"),
        "route_summary": prompt_text("planning", "PlanProposal.route_summary"),
    },
    "PlanningOpening": {
        "approach": prompt_text("planning", "PlanningOpening.approach-2"),
        "question_to_open": prompt_text("planning", "PlanningOpening.question_to_open-2"),
    },
    "PlanningAct": {
        "title": prompt_text("planning", "PlanningAct.title"),
        "listener_question": prompt_text("planning", "PlanningAct.listener_question"),
        "intended_change_in_understanding": prompt_text(
            "planning", "PlanningAct.intended_change_in_understanding"
        ),
        "prerequisite_concepts": prompt_text("planning", "PlanningAct.prerequisite_concepts-2"),
    },
    "PlanningTransitions": {
        "from_previous": prompt_text("planning", "PlanningTransitions.from_previous-2"),
        "toward_next": prompt_text("planning", "PlanningTransitions.toward_next-2"),
    },
    "PlanningEnding": {
        "answer_to_deliver": prompt_text("planning", "PlanningEnding.answer_to_deliver-2"),
    },
    "PlanningHostFunction": {
        "contribution": prompt_text("planning", "PlanningHostFunction.contribution-2"),
        "interaction_guidance": prompt_text("planning", "PlanningHostFunction.interaction_guidance-2"),
        "speech_register": prompt_text("planning", "PlanningHostFunction.speech_register"),
    },
    "PlanningDurationStrategy": {
        "assumptions": prompt_text("planning", "PlanningDurationStrategy.assumptions"),
        "optional_material": prompt_text("planning", "PlanningDurationStrategy.optional_material"),
    },
}
