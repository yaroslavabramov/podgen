"""Author-facing decisions from the approved plan, pinned for both writing stages."""

from copy import deepcopy

from podgen.domain.errors import ContractError

from .story_views import narrative_decisions


def section(acts, index):
    act = acts[index]
    scope = dict(act_id=act["act_id"], include_opening=index == 0, include_ending=index == len(acts) - 1)
    if "suggested_words" in act:
        scope["suggested_words"] = act["suggested_words"]
    return scope


def story(proposal):
    """Keep approved choices and their evidence links. Rejected pitches and review notes stay private."""
    if not proposal or not proposal.get("plan"):
        raise ContractError("writing_plan_required")
    plan = proposal["plan"]
    view = narrative_decisions(proposal)
    view["duration_strategy"] = deepcopy(plan["duration_strategy"])
    view["ending"] = deepcopy(plan["ending"])
    view["opening"]["material_refs"] = list(plan["opening"]["material_refs"])
    for act, source in zip(view["acts"], plan["acts"], strict=True):
        for field in (
            "act_id",
            "material_refs",
            "promises_opened",
            "promises_addressed",
            "limitations_to_voice",
        ):
            if field in source:
                act[field] = deepcopy(source[field])
    if proposal.get("limitations"):
        view["limitations"] = deepcopy(proposal["limitations"])
    view["unresolved_questions"] = deepcopy(proposal["research_requests"])
    return view
