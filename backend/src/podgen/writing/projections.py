"""Role-specific semantic views. No raw-corpus fallback, truncation, or prose cleanup."""

import re
from copy import deepcopy
from pathlib import PurePosixPath

from podgen.domain.errors import ContractError

from . import author_plan
from . import story_planning as story
from .card_catalog import card_id
from .craft_reference import attach_reference
from .creative_material import creative_card_view, creative_dossier_view
from .duration_views import duration_context
from .plan_selection import VERSION as SCENE_SELECTION_VERSION
from .plan_views import candidate_view
from .planning_duration import validate as validate_planning_duration
from .projection_versions import (
    CURRENT,
    V1,
    V8,
    V9,
    creative_materials,
    historical,
    script_handoff,
    validate_version,
)
from .scene_plan import is_scene_plan
from .scene_sources import link_scene_sources
from .source_passages import card_source_passages
from .source_passages import validate_strategy as validate_excerpt_strategy
from .story_views import (
    editorial_frame,
    narrative_decisions,
    selected_labels,
    story_intent,
)

CONTRACT = "editorial-role-packets/1"
VISIBLE_BYTES_LIMIT = 128 * 1024
SINGLE_INPUT_TOKEN_LIMIT = 32768
UUID = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")


def validate_model_content(value, documents=(), path=""):
    forbidden = set()
    for doc in documents:
        forbidden.update(
            (doc.path, doc.sha256, str(getattr(doc.ref, "record_id", getattr(doc.ref, "revision_id", ""))))
        )
        forbidden.add(PurePosixPath(doc.path).name)

    def walk(item, at):
        if isinstance(item, dict):
            for key, child in item.items():
                walk(child, at + "/" + key)
        elif isinstance(item, list):
            for index, child in enumerate(item):
                walk(child, at + "/" + str(index))
        elif isinstance(item, str):
            if (
                UUID.search(item)
                or re.search(r"\b[0-9a-fA-F]{64}\b", item)
                or any(token and token in item for token in forbidden)
            ):
                raise ContractError("technical_identity_in_role_input", at)

    walk(value, path)


def validate_editorial_content(packet, documents):
    validate_model_content(assignment_view(packet), documents)
    validate_model_content(knowledge_view(packet, labels=True), documents)
    validate_model_content(
        [card.story_facts for card in packet.dossier.knowledge_cards if card.story_facts is not None],
        documents,
    )


def assignment_view(packet):
    assignment = packet.assignment.model_dump(mode="json")
    assignment.pop("key")
    assignment.pop("duration_estimate", None)
    for field in ("excluded_topics", "style_guidance"):
        if not assignment[field]:
            assignment.pop(field)
    return assignment


def knowledge_view(packet, *, labels, selected=None):
    if packet.contract == "research-editorial-input/1":
        from .research_materials.views import contents

        return contents(packet)
    documents = {doc.key: doc for doc in packet.documents}
    cards = []
    for card in packet.dossier.knowledge_cards:
        if selected is not None and card_id(packet, card) not in selected:
            continue
        value = dict(
            title=card.title,
            claim=card.claim,
            context=card.context,
            limitations=list(card.limitations),
            sources=list(dict.fromkeys(documents[e.document].title for e in card.excerpts)),
        )
        if packet.contract == "editorial-input/2":
            value["label"] = card.label
            if labels:
                value["card_id"] = card.card_id
        elif labels:
            value["label"] = card.label
        cards.append(value)
    return cards


def creative_knowledge_view(
    packet, *, labels, selected=None, projection_version=None, author_source_excerpts=None
):
    documents = {doc.key: doc for doc in packet.documents}
    result = []
    for card in packet.dossier.knowledge_cards:
        identity = card_id(packet, card)
        if selected is not None and identity not in selected:
            continue
        value = creative_card_view(card, sources=[documents[quote.document].title for quote in card.excerpts])
        if projection_version == V9:
            passages = card_source_passages(card, documents, strategy=author_source_excerpts)
            if passages:
                value["source_excerpts"] = passages
        if labels:
            value["card_id" if packet.contract == "editorial-input/2" else "label"] = identity
        result.append(value)
    return result


def attach_author_support(
    payload,
    packet,
    plan,
    *,
    draft,
    selected,
    projection_version,
    plan_selection_contract,
    author_plan_handoff=None,
    author_source_excerpts=None,
    research_materials=None,
    research_navigation=False,
):
    if packet.contract == "research-editorial-input/1":
        from .research_materials.views import planning_view, selected_sections

        # The owning materials object supplies complete section text, never whole source documents.
        payload["support"] = selected_sections(research_materials, selected)
        payload.update(planning_view(research_materials, paginated=research_navigation))
        return
    if not creative_materials(projection_version):
        payload["support"] = knowledge_view(packet, labels=False, selected=selected)
        return
    linked = is_scene_plan(plan) or (plan is not None and plan_selection_contract == SCENE_SELECTION_VERSION)
    cards = creative_knowledge_view(
        packet,
        labels=bool(author_plan_handoff or linked),
        selected=selected,
        projection_version=projection_version,
        author_source_excerpts=author_source_excerpts,
    )
    if linked and not author_plan_handoff:
        frame = payload.get("story" if draft else "editorial_frame")
        link_scene_sources(frame, plan, packet, cards, draft=draft)
    payload["support"] = cards


def actionable_feedback(review, *, planning=False, projection_version=CURRENT):
    result = {
        key: deepcopy(review[key])
        for key in ("findings", "research_requests", "important_limits", "duration_note")
        if key in review and (key != "important_limits" or historical(projection_version))
    }
    result["decision" if planning else "recommendation"] = review[
        "decision" if planning else "recommendation"
    ]
    if planning:
        result["decision_reason"] = review["decision_reason"]
        if not script_handoff(projection_version):
            result["retain_sections"] = [
                dict(targets=deepcopy(row["targets"])) for row in review["strengths"]
            ]
    if script_handoff(projection_version):
        result["positive_observations"] = deepcopy(review["strengths"])
    if not planning:
        if "revision_scope" in review:
            result["revision_scope"] = deepcopy(review["revision_scope"])
        result["listener_understanding"] = review["listener_answer"]
        if not script_handoff(projection_version):
            result["retain_passages"] = [dict(anchors=deepcopy(s["anchors"])) for s in review["strengths"]]
    return result


def indexed_draft(draft):
    if draft is None:
        raise ContractError("draft_required")
    return dict(utterances=[dict(index=i, **deepcopy(row)) for i, row in enumerate(draft["utterances"])])


def role_payload(
    stage,
    materials,
    *,
    projection_version=CURRENT,
    craft_reference=None,
    candidate=None,
    plan_review=None,
    approved_plan=None,
    draft=None,
    feedback=None,
    plan_selection_contract=None,
    planning_duration_contract=None,
    author_plan_handoff=None,
    author_source_excerpts=None,
    research_navigation=False,
    story_planning=None,
):
    validate_version(projection_version)
    validate_excerpt_strategy(author_source_excerpts, projection_version)
    validate_planning_duration(planning_duration_contract, projection_version)
    packet = materials.packet
    payload = dict(output_language=materials.output_language)
    if projection_version != V1 and stage in ("review", "revise"):
        payload["draft"] = indexed_draft(draft)
    payload["assignment"] = assignment_view(packet)
    if story.applies(stage, story_planning):
        payload["assignment"] = story.assignment(payload["assignment"], story_planning)
    if script_handoff(projection_version) and stage in ("draft", "review", "revise"):
        payload["duration_context"] = duration_context(packet.assignment, draft, include_requested=False)
    if stage.startswith("plan"):
        if planning_duration_contract is not None or packet.assignment.duration_estimate is not None:
            payload["duration_context"] = duration_context(packet.assignment, include_requested=False)
        if packet.contract == "research-editorial-input/1":
            from .research_materials.views import planning_view

            payload.update(planning_view(materials, paginated=research_navigation))
        else:
            payload["dossier"] = dict(
                summary=packet.dossier.summary,
                throughline_constraints=list(packet.dossier.throughline_constraints),
                threads=[thread.model_dump(mode="json") for thread in packet.dossier.threads],
                knowledge_cards=knowledge_view(packet, labels=True),
            )
            if creative_materials(projection_version) and (
                stage in ("plan", "plan-revise")
                or projection_version in (V8, V9)
                and stage.startswith("plan-review")
            ):
                payload["dossier"] = creative_dossier_view(
                    creative_knowledge_view(packet, labels=True, projection_version=projection_version)
                )
            payload["material_catalog"] = list(materials.material_catalog)
            if stage.startswith("plan-review") and projection_version != V9:
                payload["evidence"] = evidence_view(packet)
        if candidate is not None:
            payload["candidate_plan"] = candidate_view(candidate, projection_version=projection_version)
            if is_scene_plan(candidate):
                cited = {ref for note in candidate["editorial_notes"] for ref in note["material_refs"]}
                if cited:
                    payload["note_evidence"] = [
                        row for row in evidence_view(packet) if cited.intersection(row["supports"])
                    ]
        if stage.startswith("plan-review"):
            from .plan_targets import allowed_review_targets

            payload["review_target_root"] = "The proposal itself, without a surrounding request wrapper."
            payload["allowed_review_targets"] = allowed_review_targets(payload["candidate_plan"])
        if stage == "plan-revise":
            if plan_review is None:
                raise ContractError("plan_review_required")
            payload["revision_guidance"] = actionable_feedback(
                plan_review, planning=True, projection_version=projection_version
            )
    else:
        plan = (
            approved_plan
            if approved_plan is not None
            else materials.fixed.plan.model_dump(mode="json")
            if materials.fixed
            else None
        )
        if stage == "draft":
            payload["story"] = (
                author_plan.story(plan)
                if author_plan_handoff
                else narrative_decisions(
                    plan,
                    projection_version=projection_version,
                    plan_selection_contract=plan_selection_contract,
                )
            )
        elif stage == "review":
            if projection_version == V1:
                payload["story_intent"] = story_intent(plan)
                payload["draft"] = indexed_draft(draft)
            else:
                payload["editorial_frame"] = editorial_frame(
                    plan,
                    projection_version=projection_version,
                    plan_selection_contract=plan_selection_contract,
                )
            payload["support"] = knowledge_view(packet, labels=True)
            payload["evidence"] = evidence_view(packet)
        elif stage == "revise":
            if projection_version == V1:
                payload["story_intent"] = story_intent(plan)
                payload["draft"] = indexed_draft(draft)
            elif author_plan_handoff:
                payload["editorial_frame"] = author_plan.story(plan)
            else:
                payload["editorial_frame"] = editorial_frame(
                    plan,
                    projection_version=projection_version,
                    plan_selection_contract=plan_selection_contract,
                )
            if feedback is None:
                raise ContractError("feedback_required")
            payload["revision_guidance"] = actionable_feedback(
                feedback, projection_version=projection_version
            )
        else:
            raise ContractError("unknown_role_projection")
        if stage in ("draft", "revise"):
            attach_author_support(
                payload,
                packet,
                plan,
                draft=stage == "draft",
                selected=selected_labels(plan, packet),
                author_plan_handoff=author_plan_handoff,
                research_materials=materials,
                research_navigation=research_navigation,
                author_source_excerpts=author_source_excerpts,
                projection_version=projection_version,
                plan_selection_contract=plan_selection_contract,
            )
        if historical(projection_version):
            payload["necessary_limits"] = list(packet.dossier.throughline_constraints)
    attach_reference(payload, stage, craft_reference)
    if packet.contract != "research-editorial-input/1":
        validate_model_content(payload, materials.documents)
    return payload


def evidence_view(packet):
    if packet.contract == "research-editorial-input/1":
        return []
    documents = {d.key: d for d in packet.documents}
    passages = {}
    for card in packet.dossier.knowledge_cards:
        for excerpt in card.excerpts:
            key = (excerpt.document, excerpt.start, excerpt.end)
            if key not in passages:
                passages[key] = dict(source=documents[excerpt.document].title, text=excerpt.text, supports=[])
            key_id = card_id(packet, card)
            if key_id not in passages[key]["supports"]:
                passages[key]["supports"].append(key_id)
    return list(passages.values())
