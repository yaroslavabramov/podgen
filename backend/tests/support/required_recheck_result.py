"""Shared required recheck result test inputs and helpers."""

from copy import deepcopy

from tests.assignment_cases import case
from tests.revision_cases import scope


def review(outcome="still_open", priority="optional", recommendation="keep", scale="none"):
    _, _, script, readings, _ = case("local")
    result = deepcopy(readings["reader"])
    result["findings"] = result["findings"][:1]
    result["findings"][0]["priority"] = priority
    result.update(
        reading_mode="informed",
        recommendation=recommendation,
        revision_scope=scope(scale, anchors=result["findings"][0]["anchors"] if scale != "none" else []),
        effect_on_episode="The assignment has been compared with the current speech.",
        assignment_results=[
            dict(
                assignment_id="R1",
                outcome=outcome,
                judgment="Specific outcome.",
                followup_finding=0 if outcome == "still_open" else None,
            )
        ],
    )
    if recommendation == "needs_material":
        result["research_requests"] = [
            dict(
                anchors=result["findings"][0]["anchors"],
                question="What is the basis?",
                why_needed="This necessary connection remains unsupported.",
            )
        ]
    return script, result
