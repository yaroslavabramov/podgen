"""Allowlisted cold input, independently sourced fact input, and complete attributed feedback."""

from copy import deepcopy

from podgen.domain.errors import ContractError
from podgen.writing.prompts.text import text as prompt_text

from . import fact_context
from .duration_views import duration_context, pace_acts
from .projections import (
    assignment_view,
    attach_author_support,
    indexed_draft,
    knowledge_view,
    validate_model_content,
)
from .prompt_cache import validate as validate_cache_layout
from .revision import assignment as edit_assignment
from .revision.frame import frame_view
from .revision.task_verification import accepted_editorial_decisions
from .story_views import selected_labels


def reading_audience(assignment, manifest=None):
    if manifest is not None and "reading_audience" in manifest:
        return manifest["reading_audience"]
    return assignment.listener_profile or prompt_text("role-views", "audience.default")


def reading_payload(
    stage,
    materials,
    *,
    script,
    audience=None,
    readings=None,
    decision=None,
    approved_plan=None,
    revision_operation=None,
    composition=None,
    edit_history=None,
    revision_context_contract=None,
    prompt_cache_layout=None,
    research_navigation=None,
):
    validate_cache_layout(prompt_cache_layout)
    packet = materials.packet
    payload = dict(
        script=indexed_draft(script),
        audience=audience or reading_audience(packet.assignment),
        format=materials.format,
        genre=packet.assignment.genre or "podcast",
        output_language=materials.output_language,
    )
    operation = revision_operation or {}
    phase = operation.get("phase")
    if stage == "reader-review" or (stage == "revise" and not phase):
        payload["duration_context"] = duration_context(
            packet.assignment, script, include_requested=stage == "reader-review"
        )
    if stage == "reader-review":
        return payload
    if stage not in ("fact-review", "revise"):
        raise ContractError("unknown_reading_stage")
    if stage == "fact-review":
        for field in ("audience", "genre", "format"):
            payload.pop(field)
        assignment = packet.assignment
        payload["factual_remit"] = dict(
            question=assignment.question,
            knowledge_cutoff=assignment.knowledge_cutoff,
        )
        for field in ("required_topics", "excluded_topics"):
            if topics := getattr(assignment, field):
                payload["factual_remit"][field] = list(topics)
        primary_evidence, context_excerpts = fact_context.evidence_for_materials(materials)
        context = knowledge_view(packet, labels=True)
        for card in context:
            card.pop("limitations", None)
        if primary_evidence:
            payload["evidence"] = primary_evidence
        if research_navigation:
            payload["source_bibliography"] = research_navigation.entry(includes="coverage_and_limitations")
        else:
            payload["source_bibliography"] = fact_context.bibliography(materials)
            if cautions := fact_context.research_cautions(packet):
                payload["research_cautions"] = cautions
        if context:
            key = "research_contents" if packet.contract == "research-editorial-input/1" else "context"
            payload[key] = context
        if context_excerpts:
            payload["context_excerpts"] = context_excerpts
    else:
        if readings is None or set(readings) != {"reader", "fact"}:
            raise ContractError("independent_readings_required")
        if decision is None or decision["recommendation"] != "revise":
            raise ContractError("revision_decision_required")
        plan = approved_plan or (materials.fixed.plan.model_dump(mode="json") if materials.fixed else None)
        selected = selected_labels(plan, packet) if plan else set()
        selected = set(selected)
        needed_labels = {
            label for finding in readings["fact"]["findings"] for label in finding["support_labels"]
        }
        selected.update(needed_labels)
        payload["assignment"] = assignment_view(packet)
        if phase:
            payload["assignment"].pop("duration", None)
        for field in ("format", "genre", "audience", "listener_profile"):
            outer = "audience" if field == "listener_profile" else field
            if payload["assignment"].get(field) == payload[outer]:
                del payload["assignment"][field]
        payload.update(
            frame_view(
                plan,
                composition,
                scoped="revision_scope" in readings["reader"],
                # The full outline carries per-act timing and the original length strategy.
                include_plan=operation.get("mode") == "structural" and not phase,
                act_guidance=materials.format == "solo" and research_navigation is not None,
            )
        )
        if not phase:
            pace_acts(payload.get("accepted_plan"), payload["duration_context"])
        if revision_operation is not None:
            payload["revision_operation"] = deepcopy(revision_operation)
            if phase and research_navigation is not None:
                if edit_history:
                    payload["edit_history"] = edit_history
            elif revision_operation["mode"] == "structural":
                if accepted := accepted_editorial_decisions(readings["reader"]):
                    payload["accepted_editorial_decisions"] = accepted
        if phase == "expand" and research_navigation is not None:
            from .research_materials.views import planning_view

            # No original anchors or evidence snippets refer to this new text.
            payload.update(planning_view(materials, navigation=research_navigation))
            return payload
        attach_author_support(
            payload,
            packet,
            plan,
            draft=False,
            research_materials=materials,
            research_navigation=research_navigation,
            selected=selected,
        )
        from .source_handoff import attach_task_passages

        payload["revision_tasks"] = edit_assignment.tasks(
            readings,
            payload["support"],
            timing_repair=phase == "expand",
        )
        attach_task_passages(payload, materials)
    if packet.contract != "research-editorial-input/1":
        validate_model_content(payload)
    return payload
