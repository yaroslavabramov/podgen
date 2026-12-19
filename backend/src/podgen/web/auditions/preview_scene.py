"""Product-authored scene and timing; no model planning or documentary claims."""

from podgen.writing.planning_roles import PlanningOutput
from podgen.writing.prompts.text import text as prompt_text

VERSION = "host-preview-scene/1"
SECONDS = 40


def plan(speakers):
    event = prompt_text("audition", "scene.event")
    timing = dict(min_seconds=30, max_seconds=SECONDS)
    return PlanningOutput.model_validate(
        dict(
            status="ready",
            limitations=[],
            research_requests=[],
            plan=dict(
                main_question=prompt_text("audition", "scene.main_question"),
                listener_promise=prompt_text("audition", "scene.listener_promise"),
                working_answer=prompt_text("audition", "scene.working_answer"),
                route_summary=event,
                opening=dict(
                    approach=prompt_text("audition", "scene.approach"),
                    material_refs=["K1"],
                    question_to_open=prompt_text("audition", "scene.question_to_open"),
                ),
                acts=[
                    dict(
                        act_id="a1",
                        title=prompt_text("audition", "scene.title"),
                        listener_question=prompt_text("audition", "scene.listener_question"),
                        intended_change_in_understanding=event,
                        prerequisite_concepts=[],
                        material_refs=["K1"],
                        transitions=dict(
                            from_previous=prompt_text("audition", "scene.from_previous"),
                            toward_next=prompt_text("audition", "scene.toward_next"),
                        ),
                        promises_opened=[],
                        promises_addressed=[],
                        estimated_seconds_range=timing,
                        priority="essential",
                    )
                ],
                ending=dict(
                    answer_to_deliver=prompt_text("audition", "scene.answer_to_deliver"),
                    qualifications=[],
                    promises_to_close=[],
                ),
                host_functions=[
                    dict(
                        speaker_id=s,
                        contribution=prompt_text("audition", "scene.contribution"),
                        interaction_guidance=prompt_text("audition", "scene.interaction_guidance"),
                        speech_register=prompt_text("audition", "scene.speech_register"),
                    )
                    for s in speakers
                ],
                duration_strategy=dict(
                    estimated_seconds_range=timing,
                    assumptions=[prompt_text("audition", "scene.duration_assumption")],
                    optional_material=[],
                ),
            ),
        )
    ).model_dump(mode="json")
