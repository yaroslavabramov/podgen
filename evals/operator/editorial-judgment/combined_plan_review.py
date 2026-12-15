"""One experimental plan-editor response, with ordinary findings for the planner."""

from copy import deepcopy

from podgen.writing.planning_roles import PlanReviewOutput

VERSION = "combined-plan-review/1"
QUALIFICATIONS = "qualification_findings"


def combined_schema(ordinary_schema):
    schema = deepcopy(ordinary_schema)
    properties = schema["properties"]
    if QUALIFICATIONS in properties:
        raise ValueError("Expected an ordinary plan-review schema")
    qualification_notes = {
        **properties["findings"],
        "title": "Qualification findings",
        "description": (
            "Read the opening, every act, transitions, ending, and the notes that tell the writer "
            "what to say. Locate interruptions that argue with an objection the telling never raised, "
            "or repeat a limit already clear from the account. Read the surrounding passage without "
            "the interruption. What would make the listener draw the wrong conclusion? If nothing "
            "would, ask the planner to cut it. Group repetitions and address the places they appear. "
            "Name the supported fact, attribution or uncertainty to keep. May be empty."
        ),
    }
    properties["findings"]["description"] = (
        "All other actionable findings from the full editorial and source review. Assess the "
        "assignment, selected story, opening, development, ending, feasibility and factual claims "
        "as usual. Record a missing condition here when the retained claim needs it. A passage can "
        "need a factual repair as well as removal of a separate interruption. May be empty."
    )
    properties["decision_reason"]["description"] += (
        " Account for required changes from both lists of findings."
    )
    schema["properties"] = {QUALIFICATIONS: qualification_notes, **properties}
    schema["required"] = [QUALIFICATIONS, *schema["required"]]
    return schema


def planner_review(wire_review):
    """Preserve the original wire review. Validate the decision against both sets of notes."""
    qualifications = wire_review.get(QUALIFICATIONS)
    other = wire_review.get("findings")
    if not isinstance(qualifications, list) or not isinstance(other, list):
        raise TypeError("Both review fields must be lists of findings")
    ordinary = wire_review.copy()
    del ordinary[QUALIFICATIONS]
    ordinary["findings"] = [*qualifications, *other]
    return PlanReviewOutput.model_validate(ordinary).model_dump(mode="json")
