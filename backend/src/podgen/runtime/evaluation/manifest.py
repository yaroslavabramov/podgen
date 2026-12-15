"""Pin every applicable instruction, schema, profile and complete source snapshot before inference."""

import json
import platform
from dataclasses import asdict
from importlib.metadata import version
from uuid import uuid5

from podgen.domain.contracts.common import CodeProducer
from podgen.persistence.repository import timestamp
from podgen.research.materials.contracts import is_research
from podgen.runtime.evaluation import source_tool_contract
from podgen.runtime.models import reader_transport
from podgen.writing import (
    author_plan,
    ending_guidance,
    fact_context,
    prompt_cache,
    source_passages,
    story_planning,
)
from podgen.writing.author_reply import contract_pin, offered
from podgen.writing.behavior import resolve_behavior
from podgen.writing.model_references import CATALOG_KEY, preview_references
from podgen.writing.plan_review_descriptions import PRESERVE_KEY
from podgen.writing.planning_choice import KEY as PLANNING_KEY
from podgen.writing.planning_duration import KEY as DURATION_KEY
from podgen.writing.prompts import research_runtime
from podgen.writing.prompts.snapshot import instruction_snapshot
from podgen.writing.reader_schema import V2 as LEGACY_READER_SCHEMA_VERSION
from podgen.writing.reading_audit.consistency import CURRENT as CONSISTENCY_VERSION
from podgen.writing.reading_audit.consistency import KEY as CONSISTENCY_KEY
from podgen.writing.reading_audit.memory_projection import KEY as MEMORY_KEY
from podgen.writing.reading_audit.memory_projection import STABLE_REFERENCES as MEMORY_VERSION
from podgen.writing.reading_audit.recheck_evidence_budget import KEY as EVIDENCE_KEY
from podgen.writing.reading_audit.recheck_evidence_budget import VERSION as EVIDENCE_VERSION
from podgen.writing.research_materials.source_instruction_variant import KEY as SOURCE_INSTRUCTIONS_KEY
from podgen.writing.research_materials.source_instruction_variant import pin as pin_source_instructions
from podgen.writing.revision.contracts import VERSION as REVISION_VERSION

from .compiler import COMPILER_VERSION, materials_hash
from .contracts import command_payload
from .profiles import load_profile
from .reading_workflow import VERSION, base_stage, independent
from .role_schema import stage_schema
from .script_revision import schemas as revision_schemas
from .script_revision import supports as supports_revision
from .wire_budget import input_budget_for_profile
from .workflow import profile_for, prompt_stage, stages_for


@instruction_snapshot()
def create_manifest(repo, generation, command, journal, materials):
    if command.editorial_parent_run_id is not None:
        from .editorial_continuation.source import create

        return create(command, journal, materials)
    if command.planning_parent_run_id is not None:
        from .planning_continuation.manifest import create

        return create(command, journal, materials)
    behavior = resolve_behavior(command.behavior_profile, command.editorial_pass)
    editorial = command.input_contract == "editorial-role-packets/1"
    from podgen.writing.plan_editing import DEDICATED
    from podgen.writing.plan_editing import contract as plan_editor
    from podgen.writing.plan_editing import role as plan_role

    planning_contract = behavior.planning_contract if editorial and command.plan_mode == "own-plan" else None
    story = behavior.story_planning if editorial and command.plan_mode == "own-plan" else None
    payload = materials.as_payload()
    cache_layout = prompt_cache.for_materials(behavior.prompt_cache_layout, materials) if editorial else None
    revised = supports_revision(command)
    reader_version = behavior.reader_schema if revised else LEGACY_READER_SCHEMA_VERSION
    reference = (
        behavior.craft(materials.output_language)
        if command.input_contract == "editorial-role-packets/1"
        and (
            command.initial_script_ref is None
            or command.max_script_revisions > 0
            or command.episode_editorial_policy is not None
        )
        else None
    )
    references = preview_references(materials, behavior.projection)
    tools = source_tool_contract.create(behavior, materials) if editorial else None
    producer = CodeProducer(
        kind="code",
        component="whole-episode-evaluation",
        build_id=COMPILER_VERSION,
        operation_id=command.run_id,
    )
    from podgen.runtime.models.provider_contracts import KEY as PROVIDER_KEY
    from podgen.runtime.models.provider_contracts import contract as provider_contract

    provider_contracts = {}
    prompts = {}
    shared_plan_prompts = {}
    schemas = {}
    prompt_versions = {}
    source_variants = {}
    reader_response_transport = None
    for stage in stages_for(command):
        profile = load_profile(generation, command.project_id, profile_for(command, stage), stage)
        behavior.validate_model(stage, profile)
        provider_contracts[stage] = provider_contract(profile)
        base = base_stage(stage)
        if stage == "reader-review":
            reader_response_transport = reader_transport.pin(generation, command.project_id, stage, profile)
        if independent(command) and base in ("reader-review", "fact-review", "revise"):
            role = "dual-revise" if base == "revise" else base
            if base == "reader-review" and stage != base and behavior.verification:
                role = "revision-verification"
            if base == "fact-review" and stage != base and behavior.reading_audit:
                role = "fact-verification"
        else:
            role = plan_role(prompt_stage(stage)) if command.plan_editorial_policy else prompt_stage(stage)
        from podgen.writing.research_materials.pinning import role_instructions

        if command.plan_editorial_policy and stage in DEDICATED:
            instructions = plan_editor.instructions(stage, "", planning_contract=planning_contract)
        else:
            prompt = role_instructions(
                materials, role, behavior, format=story_planning.format_for(stage, materials.format, story)
            )
            instructions = source_tool_contract.instructions(prompt.body, stage, tools)
            if command.plan_editorial_policy:
                instructions = plan_editor.instructions(stage, instructions)
        from podgen.writing.prompts.composition import identity as prompt_identity

        prompt_versions[stage] = prompt_identity(role, instructions)
        if (
            stage == "fact-review"
            and role == "fact-review"
            and is_research(getattr(materials, "packet", None))
        ):
            source_variants[stage] = pin_source_instructions(behavior, role, materials.format, instructions)
        share = command.plan_editorial_policy and stage.startswith("plan")
        identity = prompt_versions[stage]
        prompt_ref = shared_plan_prompts.get(identity) if share else None
        if prompt_ref is None:
            prompt = repo.create(
                command.project_id,
                "PromptDefinition",
                dict(
                    role=stage,
                    template=instructions,
                    placeholders=[],
                    examples=[],
                    compiler_version=COMPILER_VERSION,
                ),
                producer=producer,
                operation_id=uuid5(command.run_id, "prompt:" + stage),
            )
            prompt_ref = prompt.ref.model_dump(mode="json")
            if share:
                shared_plan_prompts[identity] = prompt_ref
        prompts[stage] = prompt_ref
        schemas[stage] = stage_schema(
            command,
            materials,
            stage,
            references,
            projection_version=behavior.projection,
            plan_review_schema_version=behavior.plan_review_schema if editorial else None,
            planning_ending_guidance=behavior.planning_ending_guidance if editorial else None,
            planning_output_contract=planning_contract,
            **({"revision_verification_contract": behavior.verification} if behavior.verification else {}),
            reader_schema_version=reader_version if independent(command) else None,
            fact_schema_version=behavior.fact_schema if revised else None,
            reading_audit_consistency_contract=CONSISTENCY_VERSION if behavior.reading_audit else None,
        )
    blob = journal.blob(
        json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    )
    manifest = dict(
        contract="writing-evaluation-run-v1",
        input_contract=command.input_contract,
        output_language=materials.output_language,
        stages=list(stages_for(command)),
        plan_mode=command.plan_mode,
        runtime_versions={"python": platform.python_version(), "openai_sdk": version("openai")},
        compiler_version=COMPILER_VERSION,
        command=command_payload(command),
        author_ref=command_payload(command)["author_ref"],
        material_refs=[d.ref.model_dump(mode="json") for d in materials.documents],
        materials_blob=blob.model_dump(mode="json"),
        materials_hash=materials_hash(payload),
        prompt_refs=prompts,
        role_instructions_versions=prompt_versions,
        **(
            {research_runtime.KEY: research_runtime.pin()}
            if tools and tools["version"] in source_tool_contract.DURABLE_VERSIONS
            else {}
        ),
        **({SOURCE_INSTRUCTIONS_KEY: source_variants} if source_variants else {}),
        anchor_repair_instructions=asdict(behavior.instructions("anchor-repair", materials.format)),
        behavior_profile=behavior.name,
        editorial_pass=behavior.editorial_pass,
        response_schemas=schemas,
        created_at=timestamp(),
        purpose="evaluation",
        semantic_acceptance=False,
        production_ready=False,
        strategy="A/whole-episode",
        source_access="frozen-text-v1",
        limitations=[
            "unaccepted staged inputs",
            "informed model review; not blind EXP-04 or independent fact-check",
            "technical script versions; canonical EpisodeSpec/StoryPlan/ScriptRevision mapping remains open",
        ],
    )
    if command.recording is not None:
        from podgen.writing.prompts.composition import read as read_prompt

        from .recording_stage import KEY as RECORDING_KEY
        from .recording_stage import pin as recording_pin
        from .recording_stage import prompt_roles

        recording_prompts = {}
        for role in prompt_roles():
            prompt = repo.create(
                command.project_id,
                "PromptDefinition",
                dict(
                    role=role,
                    template=read_prompt(role + ".md"),
                    placeholders=[],
                    examples=[],
                    compiler_version=COMPILER_VERSION,
                ),
                producer=producer,
                operation_id=uuid5(command.run_id, "prompt:" + role),
            )
            recording_prompts[role] = prompt.ref.model_dump(mode="json")
        manifest[RECORDING_KEY] = recording_pin(command.recording, recording_prompts)
    from podgen.writing.research_materials.pinning import KEY as RESEARCH_KEY
    from podgen.writing.research_materials.pinning import pin as research_pin

    research = research_pin(materials)
    if research is not None:
        manifest[RESEARCH_KEY] = research
        preparation = journal.repo.get_runtime(command.project_id, materials.shared_ref).get(
            "preparation", {}
        )
        manifest["corpus_preparation"] = dict(
            contract=preparation.get("contract", "research-material-preparation/1"),
            complete_report_urls=preparation.get("contract") == "research-material-preparation/2",
            source_acquisition=bool(preparation.get("acquisition")),
        )
    manifest[PROVIDER_KEY] = provider_contracts
    if reader_response_transport is not None:
        manifest[reader_transport.KEY] = reader_response_transport
    if editorial and behavior.plan_review_schema is not None:
        manifest[PRESERVE_KEY] = behavior.plan_review_schema
    if tools is not None:
        manifest[source_tool_contract.KEY] = tools
        if tools["version"] == "frozen-corpus-tools/8":
            from podgen.research.materials.orders import KEY as RESEARCH_REQUEST_KEY
            from podgen.research.materials.orders import VERSION as RESEARCH_REQUEST_VERSION

            manifest[RESEARCH_REQUEST_KEY] = RESEARCH_REQUEST_VERSION
    if editorial and behavior.planning_ending_guidance is not None:
        manifest[ending_guidance.KEY] = behavior.planning_ending_guidance
    if behavior.verification:
        manifest["revision_verification_contract"] = behavior.verification
    if planning_contract is not None:
        manifest[PLANNING_KEY] = planning_contract
    planning_duration = behavior.planning_duration if editorial and command.plan_mode == "own-plan" else None
    if planning_duration is not None:
        manifest[DURATION_KEY] = planning_duration
    if story is not None:
        manifest[story_planning.KEY] = story
    if editorial and tools and tools["version"] in source_tool_contract.DURABLE_VERSIONS:
        from podgen.research.line import pinning as supplemental

        if behavior.supplemental_research is not None:
            manifest[supplemental.KEY] = behavior.supplemental_research
    if reference is not None:
        manifest["craft_reference"] = reference
    if references is not None:
        manifest[CATALOG_KEY] = references.as_payload()
    if independent(command) and command.initial_script_ref is not None:
        from .script_import import load_script

        script = load_script(repo, command.project_id, command.initial_script_ref, materials.speaker_labels)
        manifest["initial_script_hash"] = materials_hash(script)
    if independent(command):
        if behavior.reading_audience_from_brief:
            manifest["reading_audience"] = behavior.audience(materials.packet.assignment)
        manifest["reader_review_schema_version"] = reader_version
        manifest["review_workflow"] = VERSION
        if behavior.reading_audit:
            manifest["reading_audit_contract"] = behavior.reading_audit
            manifest[CONSISTENCY_KEY] = CONSISTENCY_VERSION
            manifest[MEMORY_KEY] = MEMORY_VERSION
            manifest[EVIDENCE_KEY] = EVIDENCE_VERSION
    if editorial and behavior.name == "production/1":
        from podgen.domain import cost_budget

        manifest[cost_budget.KEY] = run_cost_policy(generation, journal, command)
        manifest["limitations"][1] = (
            "independent model readings; not evidence of human listening or production approval"
        )
    if revised:
        from podgen.writing.revision.context import KEY as REVISION_CONTEXT_KEY

        if context := behavior.revision_context_for(materials.format):
            manifest[REVISION_CONTEXT_KEY] = context
        manifest["fact_review_schema_version"] = behavior.fact_schema
        if editorial and behavior.fact_context is not None:
            manifest[fact_context.KEY] = behavior.fact_context
        manifest["script_revision_contract"] = REVISION_VERSION
        manifest["revision_response_schemas"] = revision_schemas(prompt_cache_layout=cache_layout)
    if command.input_contract == "editorial-role-packets/1":
        from podgen.writing.plan_selection import KEY as SELECTION_KEY

        manifest["role_projection_version"] = behavior.projection
        if cache_layout:
            manifest[prompt_cache.KEY] = cache_layout
        if behavior.author_source_excerpts:
            manifest[source_passages.KEY] = behavior.author_source_excerpts
        if behavior.author_plan_handoff:
            manifest[author_plan.KEY] = behavior.author_plan_handoff
        selection = behavior.selection
        if selection is not None:
            manifest[SELECTION_KEY] = selection
        if offered("draft", behavior.projection):
            manifest["writer_response_contract"] = contract_pin(manifest, materials.speaker_labels)
        manifest["role_input_budget"] = input_budget_for_profile(behavior.name, model_window=bool(research))
    if command.plan_mode == "own-plan":
        manifest["plan_review_target_catalog"] = "planning-output-pointers-v1"
        manifest["plan_target_repair_instructions"] = asdict(
            behavior.instructions("plan-target-repair", materials.format)
        )
    return journal.create_run(command, manifest)


def run_cost_policy(generation, journal, command):
    """Pin rates for every configured role model; material continuations share the parent's budget."""
    from podgen.domain import cost_budget
    from podgen.domain.contracts.common import ArtifactRef
    from podgen.domain.contracts.configuration import ModelProfile

    if command.episode_editorial_policy is not None and command.material_parent_run_id is not None:
        from .total_input_recovery import material_continuation

        return material_continuation(journal, command)
    refs = [
        command.writer_profile_ref,
        command.reviewer_profile_ref,
        command.planner_profile_ref,
        command.plan_reviewer_profile_ref,
    ]
    models = [
        ModelProfile.model_validate(
            generation.get(command.project_id, ArtifactRef.model_validate(ref)).payload
        ).model_revision_or_alias
        for ref in refs
        if ref is not None
    ]
    spent, parent = 0, command.material_parent_run_id
    while parent is not None:
        parent_manifest = journal.manifest(parent)
        if cost_budget.active(parent_manifest) is None:
            break
        head = journal.execution.current_head(parent) or {}
        spent += head.get("accounting", {}).get(cost_budget.FIELD, 0)
        parent = parent_manifest["command"].get("material_parent_run_id")
        parent = None if parent is None else type(command.run_id)(parent)
    return cost_budget.policy(models, limit_usd=command.initial_writing_cost_usd, spent_before_microusd=spent)
