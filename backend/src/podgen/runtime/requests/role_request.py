"""One compiler boundary for all modern semantic projections and offline previews."""

from podgen.domain.errors import ContractError
from podgen.writing import author_plan, plan_editing, prompt_cache, story_planning
from podgen.writing.author_reply import offered, sectioned, wire_schema
from podgen.writing.model_policy import EXPANSIONS, base_stage
from podgen.writing.model_references import bind_schema, preview_references
from podgen.writing.plan_editing import contract as plan_contract
from podgen.writing.projections import role_payload, validate_model_content
from podgen.writing.prompts import RoleInstructions
from podgen.writing.prompts.composition import identity
from podgen.writing.research_materials.pinning import role_instructions

from . import expansion
from .compiler import response_request
from .source_tool_contract import bind, catalog_view
from .source_tool_contract import instructions as with_tools


def stage_prompt(stage, materials, tools, story=None):
    """Compose a new run or preview once. A saved run uses its pinned instructions."""
    if stage in EXPANSIONS.values():
        body = expansion.instructions(tools)
        return RoleInstructions(identity("author-expansion", body), body)
    base = base_stage(stage)
    role = plan_editing.role(base)
    if base == "revise":
        role = "dual-revise"
    elif base != stage:
        role = {"reader-review": "revision-verification", "fact-review": "fact-verification"}[base]

    body = ""
    if stage not in plan_editing.DEDICATED:
        format = story_planning.format_for(stage, materials.format, story)
        body = role_instructions(materials, role, format=format).body
    body = plan_contract.instructions(stage, body)
    body = with_tools(body, stage, tools)
    return RoleInstructions(identity(role, body), body)


def compile_role_request(
    run_id,
    stage,
    profile,
    materials,
    instructions,
    schema,
    *,
    reference_catalog=None,
    prompt_cache_layout=None,
    source_tool_contract=None,
    messages_tool_policy=None,
    plan_revision_check=None,
    **inputs,
):
    prompt_cache.validate(prompt_cache_layout)
    navigation = catalog_view(source_tool_contract)
    payload = role_payload(stage, materials, research_navigation=navigation, **inputs)
    if navigation and stage == "draft":
        from .research_annex import attach as attach_annex

        if sectioned(schema):
            payload["current_section"] = author_plan.section(payload["story"]["acts"], 0)
        attach_annex(
            payload,
            materials,
            inputs.get("approved_plan")
            or (materials.fixed.plan.model_dump(mode="json") if materials.fixed else None),
        )
    if navigation:
        payload["research_results"] = dict(tool="list_research_results", offset=0, version=None)
    references = reference_catalog or preview_references(materials)
    if references is not None:
        payload = references.translate(payload)
        schema = bind_schema(schema, references)
    if plan_revision_check is not None:
        from podgen.writing.plan_editing.recheck import wire_comparison

        payload["revision_check"] = wire_comparison(plan_revision_check, references)
    if offered(stage):
        schema = wire_schema(schema, speaker_labels=materials.speaker_labels)
    validate_model_content(dict(instructions=instructions, schema=schema))
    body = response_request(
        run_id,
        stage,
        profile,
        payload,
        instructions,
        schema,
        prompt_cache_layout=prompt_cache_layout,
        messages_tool_policy=messages_tool_policy,
    )

    return bind(body, stage, profile, source_tool_contract)


def compile_reading_request(
    run_id,
    stage,
    profile,
    materials,
    instructions,
    schema,
    *,
    reference_catalog=None,
    fact_navigation_view=None,
    reading_audit_context=None,
    revision_tools=None,
    expansion_instructions=None,
    prompt_cache_layout=None,
    source_tool_contract=None,
    source_instruction_variant=None,
    messages_tool_policy=None,
    reader_response_transport=None,
    **inputs,
):
    from podgen.writing.reading_views import reading_payload

    navigation = catalog_view(source_tool_contract)
    payload = reading_payload(
        base_stage(stage),
        materials,
        prompt_cache_layout=prompt_cache_layout,
        research_navigation=navigation,
        **inputs,
    )
    operation = inputs.get("revision_operation") or {}
    expanding = navigation is not None and operation.get("phase") == "expand"
    if navigation and base_stage(stage) == "revise" and not expanding:
        from .research_annex import attach as attach_annex

        attach_annex(
            payload,
            materials,
            inputs.get("approved_plan")
            or (materials.fixed.plan.model_dump(mode="json") if materials.fixed else None),
        )
    if navigation and base_stage(stage) != "reader-review":
        payload["research_results"] = dict(tool="list_research_results", offset=0, version=None)
        from podgen.writing.research_materials.fact_navigation import enabled

        if enabled(source_tool_contract, stage):
            from podgen.runtime.models.fact_navigation import entry_catalog

            payload["research_results"] = (
                fact_navigation_view if fact_navigation_view is not None else entry_catalog(materials)
            )
    from podgen.writing.revision.context import DIALOGUE_VERSION

    if expanding:
        if not expansion_instructions:
            raise ContractError("expansion_instructions_required")
        instructions = expansion_instructions
        payload = expansion.brief(
            payload,
            script=payload["script"],
            operation=dict(
                mode="structural", phase="expand", version=0, words_missing=operation["words_missing"]
            ),
        )
        # The next review compares the initial commission's required tasks.
        payload["revision_tasks"] = []
    if reading_audit_context is not None:
        from podgen.writing.reading_audit.input import attach
        from podgen.writing.revision.verification import bind_assignments

        payload = attach(payload, reading_audit_context, fact=base_stage(stage) == "fact-review")
        schema = bind_assignments(
            schema,
            reading_audit_context,
            dialogue=inputs.get("revision_context_contract") == DIALOGUE_VERSION,
        )
    references = reference_catalog or preview_references(materials)
    if references is not None:
        payload = references.translate(payload)
        schema = bind_schema(schema, references)
    if offered(stage):
        schema = wire_schema(schema, speaker_labels=materials.speaker_labels)
    from podgen.writing.story_views import selected_labels

    stable_support_ids = None
    if base_stage(stage) == "revise":
        plan = inputs.get("approved_plan") or (
            materials.fixed.plan.model_dump(mode="json") if materials.fixed else None
        )
        stable_support_ids = sorted(selected_labels(plan, materials.packet)) if plan is not None else []
        if references is not None:
            stable_support_ids = references.translate({"material_refs": stable_support_ids})["material_refs"]
    body = response_request(
        run_id,
        stage,
        profile,
        payload,
        instructions,
        schema,
        prompt_cache_layout=prompt_cache_layout,
        stable_support_ids=stable_support_ids,
        messages_tool_policy=messages_tool_policy,
    )
    from podgen.runtime.models.reader_transport import compile_body
    from podgen.writing.research_materials.fact_source_mode import KEY, request

    body = bind(
        compile_body(body, stage, profile, reader_response_transport), stage, profile, source_tool_contract
    )
    if base_stage(stage) == "revise" and (inputs.get("revision_operation") or {}).get("mode") == "structural":
        from podgen.writing.revision.session import offered_tools
        from podgen.writing.revision.tools import definitions

        allowed = offered_tools(inputs["revision_operation"])
        tools = revision_tools or definitions(materials.speaker_labels)
        body["tools"] = [*body.get("tools", []), *(tool for tool in tools if tool["name"] in allowed)]
        body["tool_choice"] = "auto"
    return request(
        body,
        (source_tool_contract or {}).get(KEY),
        source_instruction_variant=source_instruction_variant,
    )
