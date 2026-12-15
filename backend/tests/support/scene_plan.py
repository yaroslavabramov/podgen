"""Shared scene plan test inputs and helpers."""

from tests.planning_choice_cases import selection


def scene_proposal(cards, speakers):
    timing = dict(min_seconds=40, max_seconds=65)
    return dict(
        status="ready",
        story_selection=selection(),
        plan=dict(
            main_question="Why does the bell sound twice?",
            listener_promise="Follow the ring as it crosses the yard.",
            working_answer="The wall returns the first bell's sound.",
            opening=dict(
                development="The bell rings once. A second sound follows across the yard.",
                material_refs=[cards[0]],
            ),
            acts=[
                dict(
                    act_id="yard",
                    title="At the wall",
                    development="A listener steps towards the far wall. The two sounds draw closer together.",
                    estimated_seconds_range=timing,
                    priority="essential",
                    material_refs=[cards[1]],
                )
            ],
            ending=dict(
                development="Back at the first step, the ringing parts again.", material_refs=[cards[2]]
            ),
            host_functions=[
                dict(
                    speaker_id=s,
                    contribution="Follow the same walk.",
                    interaction_guidance="Take the listener along.",
                    speech_register="Conversational.",
                )
                for s in speakers
            ],
            duration_strategy=dict(
                estimated_seconds_range=timing,
                assumptions=["Private timing calculation."],
                optional_material=[],
            ),
        ),
        editorial_notes=[
            dict(
                scene="opening",
                kind="editorial_choice",
                note="Private decision about the unused location.",
                material_refs=[cards[3]],
            ),
            dict(
                scene="yard",
                kind="claim_scope",
                note="The record identifies the listener's position; it gives no measured interval.",
                material_refs=[cards[4]],
            ),
        ],
        research_requests=[],
    )
