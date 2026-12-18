"""Closing-speech intent survives every planning branch, frozen wire and author handoff."""

from copy import deepcopy

from podgen.writing import author_plan
from podgen.writing.projections import role_payload
from podgen.writing.reading_views import reading_payload
from tests.source_excerpt_cases import data_and_profile
from tests.support.planning_v9 import selected

STAGES = ("plan", "plan-revise", "plan-review", "plan-review-revised")
PREVIOUS = dict(
    plan="2219c9245f9efe29c975e9ba6c89eb915fcd889f7427a49fa224b4403bf650cc",
    **{
        "plan-revise": "1eb31ffa13c7d74da40dbff8754d493249ccc77cbcde150ecf5c4ba5b50c9fd7",
        "plan-review-solo": "b042b1e96d0e77f838984b03ac4f74012834ac73a20802f00c80a64fc1355014",
        "plan-review-dialogue": "a61d3abe67d5d519802af12daaa59c014dbba6e0e55a426d9acfcde824b36935",
    },
)


def test_final_act_and_complete_closing_intent_reach_both_author_packets_losslessly():
    materials, source, _, _, script, reader, fact, _, _ = data_and_profile()
    candidate = selected(source)
    candidate["plan"]["ending"] = dict(
        last_moment="The concluding words summarize the complete selected account within its final scene.\n"
        * 100,
        why_end_here="This final scene also closes the whole account; an added afterword is unnecessary.",
        promises_to_close=["The selected question"],
    )
    act = candidate["plan"]["acts"][-1]
    act["intended_change_in_understanding"] = "The final act develops its own observation and explanation."
    act["transitions"]["toward_next"] = "Its own last words realize the closing intent about the whole story."
    frozen = deepcopy(candidate)
    args = dict(approved_plan=candidate, author_plan_handoff=author_plan.VERSION)
    draft = role_payload("draft", materials, **args)
    rewrite = reading_payload(
        "revise",
        materials,
        script=script,
        readings=dict(reader=reader, fact=fact),
        decision=dict(recommendation="revise"),
        **args,
    )
    for story in (draft["story"], rewrite["editorial_frame"]):
        assert story["ending"] == candidate["plan"]["ending"]
        assert (
            story["acts"][-1]["intended_change_in_understanding"] == act["intended_change_in_understanding"]
        )
        assert story["acts"][-1]["transitions"] == act["transitions"]
    assert candidate == frozen
