"""Compile the review or rewrite against the exact reviewed draft."""

from podgen.domain.errors import ContractError
from podgen.writing.reading_views import reading_audience

from .preview_context import PreviewContext


def compile_reading(context: PreviewContext, inputs, reader_response_transport):
    run_id, stage, profile, materials = context.run_id, context.stage, context.profile, context.materials
    snapshot = context.snapshot
    options = context.role_options()
    revision_context = context.revision_context()
    from podgen.runtime.editorial.outcome import decide
    from podgen.runtime.editorial.workflow import base_stage, combine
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
    decision = None
    if base == "revise":
        from podgen.writing.revision.context import solo_guidance

        from .revision_preview import prepare as prepare_revision

        if materials.format == "solo":
            options["solo_revision_guidance"] = (
                snapshot.manifest["solo_revision_guidance"] if snapshot else solo_guidance()
            )
        readings = dict(reader=inputs["reader_feedback"], fact=inputs["fact_feedback"])
        if snapshot:
            index = int(stage.rsplit("-", 1)[1]) - 1
            decision, _ = decide(snapshot.manifest, index, readings, inputs["draft"])
        else:
            decision = combine(readings)
        revision = prepare_revision(
            stage,
            snapshot,
            script=inputs["draft"],
            shortfall=decision.get("shortfall"),
            readings=readings,
            composition=inputs.get("composition"),
            revision_context_contract=revision_context,
        )
    return compile_reading_request(
        run_id,
        stage,
        profile,
        materials,
        instructions,
        revision.schema if revision else context.schema(),
        reader_response_transport=reader_response_transport,
        revision_context_contract=revision_context,
        reading_audit_context=audit_context,
        revision_tools=snapshot.manifest.get("revision_tools") if snapshot else None,
        fact_navigation_view=snapshot.fact_navigation_view if snapshot else None,
        audience=reading_audience(materials.packet.assignment, snapshot.manifest if snapshot else None),
        script=inputs["draft"],
        readings=readings,
        decision=decision,
        approved_plan=inputs.get("approved_plan"),
        **options,
        **(revision.inputs if revision else {}),
    )
