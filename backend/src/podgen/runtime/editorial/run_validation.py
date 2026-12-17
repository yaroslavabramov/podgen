"""Reject incompatible saved stage inputs before any outbound action."""

from podgen.domain.errors import Conflict, ContractError
from podgen.runtime.requests.compiler import materials_hash
from podgen.writing import (
    author_plan,
    ending_guidance,
    fact_context,
    prompt_cache,
    source_passages,
)
from podgen.writing.model_references import run_references
from podgen.writing.plan_review_descriptions import schema_version_from_manifest
from podgen.writing.plan_selection import from_manifest as selection_from_manifest
from podgen.writing.planning_choice import from_manifest as planning_from_manifest
from podgen.writing.planning_duration import from_manifest as duration_from_manifest
from podgen.writing.projection_versions import manifest_version
from podgen.writing.reading_audit.registry import from_manifest as audit_from_manifest
from podgen.writing.revision.context import from_manifest as revision_context_from_manifest

from .reading_workflow import VERSION, independent
from .role_schema import stage_schema
from .workflow import stages_for


def validate(command, manifest, materials, *, compiler_version):
    if command.input_contract == "editorial-role-packets/1":
        from .wire_budget import validate_manifest_budget

        if manifest.get("input_contract") != command.input_contract:
            raise ContractError("role_input_contract_changed")
        validate_manifest_budget(manifest)

    author_plan.from_manifest(manifest)
    prompt_cache.from_manifest(manifest)
    fact_context.from_manifest(manifest)
    ending_version = ending_guidance.from_manifest(manifest)
    source_passages.from_manifest(manifest)
    selection_from_manifest(manifest)
    revision_context_from_manifest(manifest)
    duration_from_manifest(manifest)
    audit_from_manifest(manifest)
    planning_contract = planning_from_manifest(manifest)
    plan_review_version = schema_version_from_manifest(manifest)
    if independent(command) and manifest.get("review_workflow") != VERSION:
        raise ContractError("review_workflow_changed")
    if manifest["compiler_version"] != compiler_version:
        raise ContractError("compiler_version_changed")
    if materials_hash(materials.as_payload()) != manifest["materials_hash"]:
        raise Conflict("frozen_materials_changed")
    references = (
        run_references(materials, manifest) if command.input_contract == "editorial-role-packets/1" else None
    )
    for stage in stages_for(command):
        if manifest["response_schemas"][stage] != stage_schema(
            command,
            materials,
            stage,
            references,
            projection_version=manifest_version(manifest),
            planning_output_contract=planning_contract,
            plan_review_schema_version=plan_review_version,
            planning_ending_guidance=ending_version,
            reader_schema_version=manifest.get("reader_review_schema_version"),
            fact_schema_version=manifest.get("fact_review_schema_version"),
            reading_audit_consistency_contract=manifest.get("reading_audit_consistency_contract"),
            revision_verification_contract=manifest.get("revision_verification_contract"),
        ):
            raise Conflict("role_output_contract_changed")
    from .script_revision import validate_manifest as validate_revision_manifest

    validate_revision_manifest(manifest)
    return references
