"""The writer's view of the accepted plan and its current composition."""

from copy import deepcopy

from .. import author_plan

FIELDS = ("authority", "main_question", "listener_promise", "route_summary", "unresolved_questions")


def expansion_frame(frame):
    """The edited script supersedes the original route and scene instructions."""
    if not frame:
        return {}
    result = {
        k: frame[k] for k in ("main_question", "listener_promise", "unresolved_questions") if frame.get(k)
    }
    limits = [
        dict(title=act["title"], limitations_to_voice=act["limitations_to_voice"])
        for act in frame.get("act_guidance", ())
        if act.get("limitations_to_voice")
    ]
    if limits:
        result["act_limits"] = limits
    return result


def frame_view(plan, composition, *, scoped, include_plan, act_guidance=False):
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
    if include_plan and starting is not None:
        result["accepted_plan"] = starting
    elif act_guidance and starting is not None:
        # The approved exclusions live in the act instructions. Keep these
        # without reintroducing the original timing targets during repairs.
        frame["act_guidance"] = [
            {
                key: act[key]
                for key in ("title", "intended_change_in_understanding", "limitations_to_voice")
                if act.get(key)
            }
            for act in starting["acts"]
        ]
    return result
