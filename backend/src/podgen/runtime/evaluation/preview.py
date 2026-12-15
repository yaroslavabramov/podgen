"""Compile ordinary and dedicated repair wires without a provider or token endpoint."""

from podgen.domain.errors import ContractError
from podgen.runtime.models.messages_tool_policy import VERSION as TOOL_POLICY
from podgen.runtime.models.provider_contracts import tool_policy
from podgen.writing import (
    author_plan,
    ending_guidance,
    fact_context,
    prompt_cache,
    source_passages,
    story_planning,
)
from podgen.writing.behavior import resolve_behavior
from podgen.writing.craft_reference import AUTHOR_STAGES, pinned_reference
from podgen.writing.model_references import preview_references
from podgen.writing.plan_review_descriptions import schema_version_from_manifest
from podgen.writing.plan_selection import from_manifest as selection_from_manifest
from podgen.writing.plan_views import candidate_view
from podgen.writing.planning_choice import from_manifest as planning_from_manifest
from podgen.writing.planning_duration import from_manifest as duration_from_manifest
from podgen.writing.planning_versions import planning_snapshot
from podgen.writing.projection_versions import manifest_version
from podgen.writing.projections import CONTRACT, validate_model_content
from podgen.writing.prompts.snapshot import instruction_snapshot
from podgen.writing.reading_audit.consistency import CURRENT as CONSISTENCY_VERSION
from podgen.writing.reading_audit.consistency import from_manifest as consistency_from_manifest
from podgen.writing.reading_views import reading_audience
from podgen.writing.research_materials.fact_source_mode import (
    for_request as source_variant_for_request,
)
from podgen.writing.research_materials.pinning import role_instructions
from podgen.writing.research_materials.schemas import adapt as research_schema
from podgen.writing.revision import verification
from podgen.writing.revision.context import from_manifest as revision_context_from_manifest

from . import source_tool_contract
from .compiler import response_request
from .repair_projection import anchor_payload, target_payload
from .role_request import compile_role_request
from .role_schema import response_schema
from .workflow import prompt_stage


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
    from podgen.writing.plan_editing import contract as plan_contract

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
    plan_review_version = (
        schema_version_from_manifest(snapshot.manifest) if snapshot else behavior.plan_review_schema
    )
    handoff = author_plan.from_manifest(snapshot.manifest) if snapshot else behavior.author_plan_handoff
    cache_layout = (
        prompt_cache.from_manifest(snapshot.manifest)
        if snapshot
        else prompt_cache.for_materials(behavior.prompt_cache_layout, materials)
    )
    ending = (
        ending_guidance.from_manifest(snapshot.manifest) if snapshot else behavior.planning_ending_guidance
    )
    excerpts = (
        source_passages.from_manifest(snapshot.manifest) if snapshot else behavior.author_source_excerpts
    )
    planning_contract = planning_from_manifest(snapshot.manifest) if snapshot else behavior.planning_contract
    planning_duration = duration_from_manifest(snapshot.manifest) if snapshot else behavior.planning_duration
    selection = selection_from_manifest(snapshot.manifest) if snapshot else behavior.selection
    from podgen.writing.model_references import run_references

    references = run_references(materials, snapshot.manifest) if snapshot else None
    revision_context = (
        revision_context_from_manifest(snapshot.manifest)
        if snapshot
        else behavior.revision_context_for(materials.format)
    )
    if stage not in AUTHOR_STAGES or (stage.startswith("revise-") and revision_context is not None):
        reference = None
    elif snapshot:
        reference = pinned_reference(snapshot.manifest)
    else:
        current = behavior.craft(materials.output_language)
        reference = current["text"] if current is not None else None
    pinned_instructions = snapshot.instructions if snapshot else None
    reader_version = (
        snapshot.manifest.get("reader_review_schema_version") if snapshot else behavior.reader_schema
    )
    fact_version = snapshot.manifest.get("fact_review_schema_version") if snapshot else behavior.fact_schema

    def schema():
        if snapshot and stage in snapshot.manifest["response_schemas"]:
            return snapshot.manifest["response_schemas"][stage]
        return research_schema(
            materials,
            stage,
            response_schema(
                stage,
                CONTRACT,
                projection_version=projection,
                planning_output_contract=planning_contract,
                plan_review_schema_version=plan_review_version,
                planning_ending_guidance=ending,
                reader_schema_version=reader_version,
                **(
                    {"revision_verification_contract": behavior.verification}
                    if behavior and behavior.verification
                    else {}
                ),
                fact_schema_version=fact_version,
                reading_audit_consistency_contract=consistency_from_manifest(snapshot.manifest)
                if snapshot
                else CONSISTENCY_VERSION
                if behavior.reading_audit
                else None,
            ),
        )

    from .reading_workflow import ALL_READING_STAGES, base_stage

    if stage in ALL_READING_STAGES:
        from .reading_workflow import combine
        from .role_request import compile_reading_request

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
        instructions = pinned_instructions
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
                prompt_cache_layout=cache_layout,
                revision_context_contract=revision_context,
            )
        return compile_reading_request(
            run_id,
            stage,
            profile,
            materials,
            instructions,
            revision.schema if revision else schema(),
            projection_version=projection,
            reference_catalog=references,
            source_tool_contract=tools,
            source_instruction_variant=source_variant_for_request(snapshot.manifest, stage)
            if snapshot
            else None,
            messages_tool_policy=messages_tool_policy,
            reader_response_transport=reader_response_transport,
            prompt_cache_layout=cache_layout,
            fact_context_contract=fact_context.from_manifest(snapshot.manifest)
            if snapshot
            else behavior.fact_context,
            plan_selection_contract=selection,
            author_plan_handoff=handoff,
            author_source_excerpts=excerpts,
            craft_reference=reference,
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
            **(revision.inputs if revision else {}),
        )
    if stage not in ("anchor-repair", "plan-target-repair"):
        instructions = pinned_instructions
        if instructions is None:
            if snapshot:
                raise ContractError("preview_stage_not_pinned")
            role = prompt_stage(stage)
            instructions = role_instructions(
                materials, role, behavior, format=story_planning.format_for(stage, materials.format, story)
            ).body
            instructions = source_tool_contract.instructions(instructions, stage, tools)
            if plan_editorial_policy and stage == plan_editing.ORDINARY[0]:
                instructions = plan_contract.instructions(stage, instructions)
        return compile_role_request(
            run_id,
            stage,
            profile,
            materials,
            instructions,
            schema(),
            projection_version=projection,
            reference_catalog=references,
            source_tool_contract=tools,
            messages_tool_policy=messages_tool_policy,
            prompt_cache_layout=cache_layout,
            plan_selection_contract=selection,
            author_plan_handoff=handoff,
            author_source_excerpts=excerpts,
            planning_duration_contract=planning_duration,
            story_planning=story,
            craft_reference=reference,
            **inputs,
        )
    if stage == "anchor-repair":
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
                inputs["feedback"], revision_verification_contract=verification_pin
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
    else:
        from podgen.writing.plan_targets import PlanTargetChoices, PlanTargetRepair
        from podgen.writing.planning_roles import PlanReviewOutput

        plan = PlanTargetRepair.build(
            planning_snapshot(candidate_view(inputs["candidate"], projection_version=projection)),
            PlanReviewOutput.model_validate(inputs["plan_review"]),
            materials.material_catalog,
        )
        if not plan.invalid:
            raise ContractError("plan_target_repair_not_eligible")
        payload = target_payload(plan)
        instructions = (
            snapshot.manifest["plan_target_repair_instructions"]["body"]
            if snapshot
            else behavior.instructions("plan-target-repair", materials.format).body
        )
        model = PlanTargetChoices
        role_stage = "plan-review"
        name = "plan_target_choices"
    if snapshot is None:
        references = preview_references(materials, projection)
    if references is not None:
        payload = references.translate(payload)
    schema = model.model_json_schema()
    validate_model_content(dict(instructions=instructions, input=payload, schema=schema), materials.documents)
    body = response_request(
        run_id,
        role_stage,
        profile,
        payload,
        instructions,
        schema,
        prompt_cache_layout=cache_layout,
        messages_tool_policy=messages_tool_policy,
    )
    body["text"]["format"]["name"] = name
    return body
