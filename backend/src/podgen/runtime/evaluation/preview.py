"""Compile ordinary and dedicated repair wires without a provider or token endpoint."""

from podgen.domain.errors import ContractError
from podgen.runtime.editorial.reading_workflow import ALL_READING_STAGES
from podgen.runtime.editorial.workflow import prompt_stage
from podgen.runtime.models.messages_tool_policy import VERSION as TOOL_POLICY
from podgen.runtime.models.provider_contracts import tool_policy
from podgen.runtime.requests import source_tool_contract
from podgen.runtime.requests.role_request import compile_role_request
from podgen.writing import story_planning
from podgen.writing.behavior import resolve_behavior
from podgen.writing.planning_duration import from_manifest as duration_from_manifest
from podgen.writing.projection_versions import manifest_version
from podgen.writing.prompts.snapshot import instruction_snapshot
from podgen.writing.research_materials.pinning import role_instructions
from podgen.writing.revision import verification

from .preview_context import PreviewContext
from .preview_reading import compile_reading
from .preview_repair import compile_repair


@instruction_snapshot()
def preview_request(
    run_id,
    stage,
    profile,
    materials,
    *,
    snapshot=None,
    behavior_profile=None,
    editorial_pass=None,
    plan_editorial_policy=None,
    reader_response_transport=None,
    **inputs,
):
    from podgen.writing import plan_editing

    from .editorial_continuation.preview import resolve as resolve_editorial_inputs
    from .planning_continuation.preview import validate as validate_continuation_preview
    from .preview_inputs import validate_preview_inputs, validate_preview_snapshots

    inputs = resolve_editorial_inputs(snapshot, inputs)
    if plan_editorial_policy is not None and (
        plan_editorial_policy not in plan_editing.VERSIONS
        or snapshot
        and snapshot.manifest["command"].get(plan_editing.KEY) != plan_editorial_policy
    ):
        raise ContractError("preview_plan_editorial_policy_mismatch")
    if not snapshot and plan_editorial_policy and stage in plan_editing.ORDINARY[1:]:
        raise ContractError("preview_requires_prepared_plan_reading")

    if snapshot and (
        behavior_profile is not None
        and behavior_profile != snapshot.manifest.get("behavior_profile")
        or editorial_pass is not None
        and editorial_pass != snapshot.manifest.get("editorial_pass", 1)
    ):
        raise ContractError("preview_behavior_profile_mismatch")
    messages_tool_policy = tool_policy(snapshot.manifest, stage) if snapshot else TOOL_POLICY
    behavior = None if snapshot else resolve_behavior(behavior_profile, editorial_pass or 1)
    tools = (
        source_tool_contract.from_manifest(snapshot.manifest)
        if snapshot
        else source_tool_contract.create(behavior, materials)
    )
    if behavior:
        behavior.validate_model(stage, profile)
    projection = manifest_version(snapshot.manifest) if snapshot else behavior.projection
    if snapshot:
        from podgen.runtime.models.provider_contracts import validate as validate_provider_contract
        from podgen.runtime.models.reader_transport import for_stage

        validate_provider_contract(snapshot.manifest, stage, profile)
        reader_response_transport = for_stage(snapshot.manifest, stage)
        from podgen.writing.author_reply import verify_pin

        verify_pin(snapshot.manifest, materials.speaker_labels)
    if snapshot and snapshot.fact_plan is not None:
        if inputs.get("approved_plan") not in (None, snapshot.fact_plan):
            raise ContractError("preview_claim_scope_plan_mismatch")
        inputs["approved_plan"] = snapshot.fact_plan
    from .plan_editing.preview import preview as plan_preview

    edited = plan_preview(
        run_id, stage, profile, materials, snapshot, behavior, projection, inputs, messages_tool_policy
    )
    if edited is not None:
        return edited
    validate_preview_inputs(stage, fixed=materials.fixed is not None, inputs=inputs)
    verification_pin = snapshot.manifest.get(verification.KEY) if snapshot else behavior.verification
    story = story_planning.from_manifest(snapshot.manifest) if snapshot else behavior.story_planning
    validate_preview_snapshots(
        stage,
        materials,
        inputs,
        projection_version=projection,
        revision_verification_contract=verification_pin,
        story_planning=story,
    )
    validate_continuation_preview(stage, snapshot, inputs)
    inputs = {key: value for key, value in inputs.items() if value is not None}
    context = PreviewContext(
        run_id=run_id,
        stage=stage,
        profile=profile,
        materials=materials,
        snapshot=snapshot,
        behavior=behavior,
        projection=projection,
        tools=tools,
        messages_tool_policy=messages_tool_policy,
        verification_pin=verification_pin,
    )
    if stage in ("anchor-repair", "plan-target-repair"):
        return compile_repair(context, inputs)
    if stage in ALL_READING_STAGES:
        return compile_reading(context, inputs, reader_response_transport)
    instructions = snapshot.instructions if snapshot else None
    if instructions is None:
        if snapshot:
            raise ContractError("preview_stage_not_pinned")
        role = prompt_stage(stage)
        instructions = role_instructions(
            materials, role, behavior, format=story_planning.format_for(stage, materials.format, story)
        ).body
        instructions = source_tool_contract.instructions(instructions, stage, tools)
        if plan_editorial_policy and stage == plan_editing.ORDINARY[0]:
            from podgen.writing.plan_editing import contract as plan_contract

            instructions = plan_contract.instructions(stage, instructions)
    duration = duration_from_manifest(snapshot.manifest) if snapshot else behavior.planning_duration
    return compile_role_request(
        run_id,
        stage,
        profile,
        materials,
        instructions,
        context.schema(),
        planning_duration_contract=duration,
        story_planning=story,
        **context.role_options(),
        **inputs,
    )
