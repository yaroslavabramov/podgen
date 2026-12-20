"""Compile the review or rewrite against the exact reviewed draft."""

from podgen.domain.errors import ContractError
from podgen.writing import duration_views
from podgen.writing.model_policy import EXPANSIONS
from podgen.writing.reading_views import reading_audience
from podgen.writing.research_materials.fact_source_mode import (
    for_request as source_variant_for_request,
)

from .preview_context import PreviewContext


def compile_reading(context: PreviewContext, inputs, reader_response_transport):
    run_id, stage, profile, materials = context.run_id, context.stage, context.profile, context.materials
    snapshot = context.snapshot
    options = context.role_options()
    revision_context = context.revision_context()
    from podgen.runtime.editorial.workflow import base_stage, combine
    from podgen.runtime.requests import expansion
    from podgen.runtime.requests.role_request import compile_reading_request

    base = base_stage(stage)
    audit_context = snapshot.reading_audit_context if snapshot else None
    if snapshot is None and stage == base and base in ("reader-review", "fact-review"):
        from podgen.writing.reading_audit.input import initial_context

        audit_context = initial_context(fact=base == "fact-review")
    if snapshot and base in ("reader-review", "fact-review"):
        if audit_context is None or snapshot.script != inputs["draft"]:
            raise ContractError("preview_reading_audit_source_mismatch")
    instructions = context.instructions()
    readings = None
    revision = None
    gap = None
    if base == "revise":
        from .revision_preview import prepare as prepare_revision

        # A standalone edit has no episode contract. Episode previews use its pinned minimum.
        if snapshot:
            gap = duration_views.shortfall(snapshot.manifest.get("solo_word_budget"), inputs["draft"])
        if stage in EXPANSIONS.values():
            if not gap or not snapshot.expansion_readings:
                raise ContractError("preview_expansion_missing")
            readings = snapshot.expansion_readings
        else:
            readings = dict(reader=inputs["reader_feedback"], fact=inputs["fact_feedback"])
        revision = prepare_revision(
            stage,
            snapshot,
            script=inputs["draft"],
            shortfall=gap,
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
        revision_context_contract=revision_context,
        reading_audit_context=audit_context,
        revision_tools=snapshot.manifest.get("revision_tools") if snapshot else None,
        expansion_instructions=snapshot.manifest.get(expansion.KEY) if snapshot else None,
        fact_navigation_view=snapshot.fact_navigation_view if snapshot else None,
        audience=reading_audience(materials.packet.assignment, snapshot.manifest if snapshot else None),
        script=inputs["draft"],
        readings=readings,
        decision=combine(
            readings,
            shortfall=gap,
        )
        if readings
        else None,
        approved_plan=inputs.get("approved_plan"),
        **options,
        **(revision.inputs if revision else {}),
    )
