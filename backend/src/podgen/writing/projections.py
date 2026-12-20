"""Role-specific semantic views. No raw-corpus fallback, truncation, or prose cleanup."""

from copy import deepcopy

from podgen.domain.errors import ContractError
from podgen.writing.prompts.text import text as prompt_text

from . import author_plan
from . import story_planning as story
from .duration_views import duration_context, pace_acts
from .packet_views import assignment_view as assignment_view
from .packet_views import validate_model_content as validate_model_content
from .plan_views import candidate_view
from .story_views import selected_labels

CONTRACT = "editorial-role-packets/1"


def attach_author_support(payload, *, selected, research_materials, research_navigation=None):
    from .research_materials.views import planning_view, selected_sections

    # The owning materials object supplies complete section text, never whole source documents.
    payload["support"] = selected_sections(research_materials, selected)
    payload.update(planning_view(research_materials, navigation=research_navigation))


def actionable_feedback(review, *, planning=False):
    result = {
        key: deepcopy(review[key])
        for key in ("findings", "research_requests", "duration_note")
        if key in review
    }
    result["decision" if planning else "recommendation"] = review[
        "decision" if planning else "recommendation"
    ]
    if planning:
        result["decision_reason"] = review["decision_reason"]
    result["positive_observations"] = deepcopy(review["strengths"])
    if not planning:
        if "revision_scope" in review:
            result["revision_scope"] = deepcopy(review["revision_scope"])
        result["listener_understanding"] = review["listener_answer"]
    return result


def indexed_draft(draft):
    if draft is None:
        raise ContractError("draft_required")
    return dict(utterances=[dict(index=i, **deepcopy(row)) for i, row in enumerate(draft["utterances"])])


def role_payload(
    stage,
    materials,
    *,
    craft_reference=None,
    candidate=None,
    plan_review=None,
    approved_plan=None,
    draft=None,
    feedback=None,
    research_navigation=None,
    story_planning=None,
):
    packet = materials.packet
    payload = dict(output_language=materials.output_language)
    payload["assignment"] = assignment_view(packet)
    if story.applies(stage, story_planning):
        payload["assignment"] = story.assignment(payload["assignment"], story_planning)
    timing = duration_context(packet.assignment, draft if stage == "draft" else None, include_requested=False)
    if timing:
        payload["duration_context"] = timing
    if stage.startswith("plan"):
        from .research_materials.views import planning_view

        payload.update(planning_view(materials, navigation=research_navigation))
        if candidate is not None:
            payload["candidate_plan"] = candidate_view(candidate)
        if stage.startswith("plan-review"):
            from .plan_targets import allowed_review_targets

            payload["review_target_root"] = prompt_text("role-views", "review_target_root")
            payload["allowed_review_targets"] = allowed_review_targets(payload["candidate_plan"])
        if stage == "plan-revise":
            if plan_review is None:
                raise ContractError("plan_review_required")
            payload["revision_guidance"] = actionable_feedback(plan_review, planning=True)
    else:
        plan = (
            approved_plan
            if approved_plan is not None
            else materials.fixed.plan.model_dump(mode="json")
            if materials.fixed
            else None
        )
        if stage == "draft":
            payload["story"] = author_plan.story(plan)
        else:
            raise ContractError("unknown_role_projection")
        pace_acts(payload["story"], timing)
        attach_author_support(
            payload,
            selected=selected_labels(plan, packet),
            research_materials=materials,
            research_navigation=research_navigation,
        )
    if stage == "draft" and craft_reference is not None:
        payload["craft_reference"] = craft_reference
    return payload
