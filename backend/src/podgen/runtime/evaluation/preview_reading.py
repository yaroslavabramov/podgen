"""Compile the review or rewrite against the exact reviewed draft."""

from podgen.domain.errors import ContractError
from podgen.runtime.requests import source_tool_contract
from podgen.writing import (
    fact_context,
)
from podgen.writing.reading_audit.consistency import CURRENT as CONSISTENCY_VERSION
from podgen.writing.reading_audit.consistency import from_manifest as consistency_from_manifest
from podgen.writing.reading_views import reading_audience
from podgen.writing.research_materials.fact_source_mode import (
    for_request as source_variant_for_request,
)
from podgen.writing.research_materials.pinning import role_instructions
from podgen.writing.revision import verification

from .preview_context import PreviewContext


def compile_reading(context: PreviewContext, inputs, reader_response_transport):
    run_id, stage, profile, materials = context.run_id, context.stage, context.profile, context.materials
    snapshot, behavior, tools = context.snapshot, context.behavior, context.tools
    verification_pin = context.verification_pin
    options = context.role_options()
    revision_context = context.revision_context()
    from podgen.runtime.editorial.reading_workflow import base_stage, combine
    from podgen.runtime.requests.role_request import compile_reading_request

    base = base_stage(stage)
    audit_context = snapshot.reading_audit_context if snapshot else None
    if (
        snapshot is None
        and behavior.reading_audit
        and stage == base
        and base in ("reader-review", "fact-review")
    ):
        from podgen.writing.reading_audit.input import initial_context

        audit_context = initial_context(fact=base == "fact-review")
    if (
        snapshot
        and snapshot.manifest.get("reading_audit_contract")
        and base in ("reader-review", "fact-review")
    ):
        if audit_context is None or snapshot.script != inputs["draft"]:
            raise ContractError("preview_reading_audit_source_mismatch")
    recheck = None
    if audit_context is None and verification.applies(stage, verification_pin):
        if snapshot is None:
            raise ContractError("preview_revision_verification_requires_saved_rewrite")
        if snapshot.script != inputs["draft"] or snapshot.revision_comparison is None:
            raise ContractError("preview_revision_verification_source_mismatch")
        recheck = snapshot.revision_comparison
    instructions = snapshot.instructions if snapshot else None
    if instructions is None:
        if snapshot:
            raise ContractError("preview_stage_not_pinned")
        role = "dual-revise" if base == "revise" else base
        if stage != base and base == "reader-review" and behavior.verification:
            role = "revision-verification"
        if stage != base and base == "fact-review" and behavior.reading_audit:
            role = "fact-verification"
        instructions = role_instructions(materials, role, behavior).body
        instructions = source_tool_contract.instructions(instructions, stage, tools)
    readings = None
    revision = None
    if base == "revise":
        readings = dict(reader=inputs["reader_feedback"], fact=inputs["fact_feedback"])
        from .revision_preview import prepare as prepare_revision

        revision = prepare_revision(
            stage,
            snapshot,
            script=inputs["draft"],
            readings=readings,
            composition=inputs.get("composition"),
            prompt_cache_layout=options["prompt_cache_layout"],
            revision_context_contract=revision_context,
        )
    return compile_reading_request(
        run_id,
        stage,
        profile,
        materials,
        instructions,
        revision.schema if revision else context.schema(),
        source_instruction_variant=source_variant_for_request(snapshot.manifest, stage) if snapshot else None,
        reader_response_transport=reader_response_transport,
        fact_context_contract=fact_context.from_manifest(snapshot.manifest)
        if snapshot
        else behavior.fact_context,
        revision_context_contract=revision_context,
        revision_comparison=recheck,
        reading_audit_context=audit_context,
        fact_navigation_view=snapshot.fact_navigation_view if snapshot else None,
        audience=reading_audience(materials.packet.assignment, snapshot.manifest)
        if snapshot
        else behavior.audience(materials.packet.assignment),
        script=inputs["draft"],
        readings=readings,
        decision=combine(
            readings,
            consistency_contract=consistency_from_manifest(snapshot.manifest)
            if snapshot
            else CONSISTENCY_VERSION
            if behavior.reading_audit
            else None,
        )
        if readings
        else None,
        approved_plan=inputs.get("approved_plan"),
        **options,
        **(revision.inputs if revision else {}),
    )
