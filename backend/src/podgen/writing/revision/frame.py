"""The writer's view of the accepted plan and its current composition."""

from copy import deepcopy

from .. import author_plan

FIELDS = ("authority", "main_question", "listener_promise", "route_summary", "unresolved_questions")


def frame_view(plan, composition, *, scoped, mode):
    starting = author_plan.story(plan) if plan else None
    if starting is not None and scoped:
        starting["authority"] = "revisable_authorial_decisions"
    result = dict(editorial_frame=starting) if starting is not None else {}
    if starting is None and composition is None:
        return result
    frame = {key: deepcopy(starting[key]) for key in FIELDS if starting is not None and key in starting}
    if starting is None:
        frame["authority"] = "revisable_authorial_decisions"
    if composition is not None:
        frame.update(
            {key: deepcopy(composition[key]) for key in FIELDS if key != "authority" and key in composition}
        )
    result["editorial_frame"] = frame
    if mode == "structural" and starting is not None:
        result["accepted_plan"] = starting
    return result
