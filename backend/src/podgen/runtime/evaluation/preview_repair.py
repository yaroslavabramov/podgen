"""Prepare a constrained technical repair request for an eligible saved output."""

from podgen.domain.errors import ContractError
from podgen.runtime.editorial.repair_projection import anchor_payload
from podgen.runtime.requests.compiler import response_request
from podgen.writing.model_references import preview_references
from podgen.writing.projections import validate_model_content

from .preview_context import PreviewContext


def compile_repair(context: PreviewContext, inputs):
    run_id, stage, profile, materials = context.run_id, context.stage, context.profile, context.materials
    snapshot, behavior = context.snapshot, context.behavior
    if stage != "anchor-repair":
        raise ContractError("unknown_repair_stage")
    from podgen.writing.anchor_selection import AnchorChoices, AnchorRepairPlan
    from podgen.writing.fact_review import FactFeedback
    from podgen.writing.roles import EditorialFeedback, WriteOutput

    feedback_model = (
        FactFeedback
        if any("support_labels" in row for row in inputs["feedback"]["findings"])
        else EditorialFeedback
    )
    if "revision_scope" in inputs["feedback"]:
        from podgen.writing.reader_schema import snapshot_model

        feedback_model = snapshot_model(
            inputs["feedback"], revision_verification_contract=context.verification_pin
        )
    plan = AnchorRepairPlan.build(
        WriteOutput.model_validate(inputs["draft"]), feedback_model.model_validate(inputs["feedback"])
    )
    if not plan.broken:
        raise ContractError("review_anchor_repair_not_eligible")
    payload = anchor_payload(plan)
    instructions = (
        snapshot.manifest["anchor_repair_instructions"]["body"]
        if snapshot
        else behavior.instructions("anchor-repair", materials.format).body
    )
    model = AnchorChoices
    role_stage = "fact-review" if feedback_model == FactFeedback else "review"
    name = "anchor_choices"
    references = context.references() if snapshot else preview_references(materials, context.projection)
    if references is not None:
        payload = references.translate(payload)
    schema = model.model_json_schema()
    validate_model_content(dict(instructions=instructions, input=payload, schema=schema))
    body = response_request(
        run_id,
        role_stage,
        profile,
        payload,
        instructions,
        schema,
        prompt_cache_layout=context.cache_layout(),
        messages_tool_policy=context.messages_tool_policy,
    )
    body["text"]["format"]["name"] = name
    return body
