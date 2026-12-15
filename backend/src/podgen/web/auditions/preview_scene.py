"""Product-authored scene and timing; no model planning or documentary claims."""

from podgen.writing.planning_roles import PlanningOutput

VERSION = "host-preview-scene/1"
SECONDS = 40


def plan(speakers):
    event = "Lena and Sasha stop for coffee, miss the last train by two minutes, and decide to leave earlier next time. This is a fictional scene."
    timing = dict(min_seconds=30, max_seconds=SECONDS)
    return PlanningOutput.model_validate(
        dict(
            status="ready",
            limitations=[],
            research_requests=[],
            plan=dict(
                main_question="How did a quick coffee stop make them miss the train?",
                listener_promise="A short complete story about a small decision going wrong.",
                working_answer="The coffee order was delayed and traffic used up their remaining time.",
                route_summary=event,
                opening=dict(
                    approach="Start with the decision to get coffee.",
                    material_refs=["K1"],
                    question_to_open="Was there enough time?",
                ),
                acts=[
                    dict(
                        act_id="a1",
                        title="The missed train",
                        listener_question="What went wrong?",
                        intended_change_in_understanding=event,
                        prerequisite_concepts=[],
                        material_refs=["K1"],
                        transitions=dict(
                            from_previous="The coffee order is late.",
                            toward_next="They reach an empty platform.",
                        ),
                        promises_opened=[],
                        promises_addressed=[],
                        estimated_seconds_range=timing,
                        priority="essential",
                    )
                ],
                ending=dict(
                    answer_to_deliver="Next time they bring coffee from home and arrive early.",
                    qualifications=[],
                    promises_to_close=[],
                ),
                host_functions=[
                    dict(
                        speaker_id=s,
                        contribution="Tell or react to the supplied scene according to your usual host role.",
                        interaction_guidance="Use the configured manner and relationship.",
                        speech_register="Natural spoken conversation.",
                    )
                    for s in speakers
                ],
                duration_strategy=dict(
                    estimated_seconds_range=timing,
                    assumptions=["Opening and ending are included in the single act."],
                    optional_material=[],
                ),
            ),
        )
    ).model_dump(mode="json")
