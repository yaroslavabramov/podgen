"""Semantic views of a saved plan for the writer and reviewers."""

from copy import deepcopy

from podgen.domain.errors import ContractError

from .card_catalog import catalog
from .plan_selection import attach as attach_selection
from .projection_versions import CURRENT


def selected_labels(plan, packet):
    if plan is None or plan.get("plan") is None:
        raise ContractError("writing_plan_required")
    body = plan["plan"]
    refs = [
        *body["opening"]["material_refs"],
        *(ref for act in body["acts"] for ref in act["material_refs"]),
        *(ref for question in plan["research_requests"] for ref in question["material_refs"]),
    ]
    if packet.contract == "research-editorial-input/1":
        refs.extend(ref for note in plan.get("editorial_notes", []) for ref in note.get("material_refs", []))
    if set(refs) - set(catalog(packet)):
        raise ContractError("unknown_editorial_support_label")
    return set(refs)


def narrative_decisions(plan, *, projection_version=CURRENT, plan_selection_contract=None):
    source = plan["plan"]
    if source is None:
        raise ContractError("writing_plan_required")
    duration = source["duration_strategy"]
    result = dict(
        main_question=source["main_question"],
        listener_promise=source["listener_promise"],
        duration_strategy=dict(estimated_seconds_range=deepcopy(duration["estimated_seconds_range"])),
        episode_answer=source["working_answer"],
        ending=deepcopy(source["ending"]) if "last_moment" in source["ending"] else None,
        opening={key: deepcopy(source["opening"][key]) for key in ("approach", "question_to_open")},
        route_summary=source["route_summary"],
    )
    act_fields = (
        "title",
        "listener_question",
        "intended_change_in_understanding",
        "prerequisite_concepts",
        "transitions",
        "estimated_seconds_range",
    )
    result["acts"] = [
        {**{key: deepcopy(act[key]) for key in act_fields}, "suggested_priority": deepcopy(act["priority"])}
        for act in source["acts"]
    ]
    result["authority"] = "revisable_authorial_decisions"
    result["speaker_contributions"] = [
        dict(
            speaker=host["speaker_id"],
            contribution=host["contribution"],
            interaction_purpose=host["interaction_guidance"],
            speech_register=host["speech_register"],
        )
        for host in source["host_functions"]
    ]
    result["unresolved_questions"] = [
        dict(question=q["question"], why_needed=q["why_needed"]) for q in plan["research_requests"]
    ]
    attach_selection(result, plan, version=plan_selection_contract, projection=projection_version)
    return result


def story_intent(plan):
    if plan is None or plan.get("plan") is None:
        raise ContractError("writing_plan_required")
    body = plan["plan"]
    return dict(
        answer=body["ending"].get("answer_to_deliver", body["working_answer"]),
        qualifications=deepcopy(body["ending"].get("qualifications", [])),
        steps=[
            dict(
                question=act["listener_question"],
                change=act["intended_change_in_understanding"],
                transition=deepcopy(act["transitions"]),
            )
            for act in body["acts"]
        ],
    )


def editorial_frame(plan, *, projection_version=CURRENT, plan_selection_contract=None):
    if plan is None or plan.get("plan") is None:
        raise ContractError("writing_plan_required")
    body = plan["plan"]
    result = dict(
        main_question=body["main_question"],
        listener_promise=body["listener_promise"],
        route_summary=body["route_summary"],
        authority="revisable_authorial_decisions",
        episode_answer=body["working_answer"],
        ending=deepcopy(body["ending"]) if "last_moment" in body["ending"] else None,
        unresolved_questions=[
            dict(question=q["question"], why_needed=q["why_needed"]) for q in plan["research_requests"]
        ],
    )
    attach_selection(result, plan, version=plan_selection_contract, projection=projection_version)
    return result
