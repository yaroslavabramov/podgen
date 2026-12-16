"""Prepare a pinned reading assignment or bind the exact archived request."""

from dataclasses import dataclass
from uuid import uuid5

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.contracts.configuration import ModelProfile
from podgen.domain.errors import Conflict
from podgen.runtime.evaluation import source_tool_contract
from podgen.runtime.models import reader_transport
from podgen.runtime.models.provider_contracts import tool_policy
from podgen.writing import author_plan, fact_context, prompt_cache, source_passages
from podgen.writing.craft_reference import pinned_reference
from podgen.writing.model_references import CATALOG_KEY, ModelReferences, run_references
from podgen.writing.plan_selection import from_manifest as selection_from_manifest
from podgen.writing.projection_versions import script_handoff
from podgen.writing.reading_views import reading_audience
from podgen.writing.research_materials.fact_source_mode import (
    for_request as source_variant_for_request,
)
from podgen.writing.revision import verification
from podgen.writing.revision.context import from_manifest as revision_context_from_manifest

from .profiles import load_assignment
from .reading_audit.source import AuditContext
from .reading_audit.source import prepare as prepare_audit
from .reading_history import ReviewedScript, Revision
from .reading_workflow import VERSION, base_stage
from .revision_invocation import RevisionInvocation
from .revision_invocation import prepare as prepare_revision
from .role_request import compile_reading_request
from .workflow import output_model, profile_for


@dataclass(frozen=True)
class ReadingInput:
    stage: str
    script: dict
    script_ref: dict
    readings: dict | None
    reading_refs: dict | None
    decision: dict | None
    approved_plan: dict | None
    active: Revision | None
    reviewed: ReviewedScript | None

    @property
    def base(self):
        return base_stage(self.stage)


@dataclass(frozen=True)
class Commission:
    source: ReadingInput
    invocation: dict
    profile: ModelProfile
    model: type
    references: ModelReferences | None
    audit: AuditContext | None
    recheck: dict | None
    revision: RevisionInvocation | None
    context: dict
    issued: tuple | None
    saved: dict


def prepare(journal, generation, command, manifest, materials, source):
    stage, script, script_ref = source.stage, source.script, source.script_ref
    approved_plan, reading_refs = source.approved_plan, source.reading_refs
    references = run_references(materials, manifest)
    base = base_stage(stage)
    with journal.read_operation():
        audit = prepare_audit(
            journal, command.run_id, stage, manifest, materials, script, script_ref, active=source.active
        )
    recheck_pin = manifest.get(verification.KEY)
    recheck = None
    if audit is None and verification.applies(stage, recheck_pin):
        from . import recheck_source

        _, recheck = recheck_source.load(
            journal, command.run_id, stage, version=recheck_pin, script_ref=script_ref, script=script
        )
    model = output_model(
        stage,
        reader_schema_version=manifest.get("reader_review_schema_version"),
        fact_schema_version=manifest.get("fact_review_schema_version"),
        revision_verification_contract=recheck_pin,
        reading_audit_consistency_contract=manifest.get("reading_audit_consistency_contract"),
    )
    revision = prepare_revision(
        journal,
        stage,
        manifest,
        script=script,
        script_ref=script_ref,
        readings=source.readings,
        reading_refs=reading_refs,
        speakers=materials.speaker_labels,
        reviewed=source.reviewed,
        approved_plan=approved_plan
        or (materials.fixed.plan.model_dump(mode="json") if materials.fixed else None),
    )
    if revision:
        model = revision.model
    profile_ref = profile_for(command, stage)
    context = dict(
        review_workflow=VERSION,
        role_projection_version=manifest["role_projection_version"],
        role_input_contract=command.input_contract,
        script_ref=script_ref,
        script_hash=digest(script),
        reading_refs=reading_refs if base == "revise" else None,
        profile_ref=profile_ref.model_dump(mode="json"),
        prompt_ref=manifest["prompt_refs"][stage],
        manifest_ref=RuntimeRef(
            record_kind="context_assembly", record_id=uuid5(command.run_id, "manifest")
        ).model_dump(mode="json"),
        materials_hash=manifest["materials_hash"],
    )
    if references is not None:
        context[CATALOG_KEY] = references.as_payload()
    if recheck is not None:
        context["revision_verification"] = dict(contract=recheck_pin, comparison_hash=digest(recheck))
    if audit is not None:
        context["reading_audit"] = audit.binding
    if revision:
        context.update(revision.context)
    from podgen.writing.scene_plan import is_scene_plan

    selected = approved_plan or (materials.fixed.plan.model_dump(mode="json") if materials.fixed else None)
    if script_handoff(manifest["role_projection_version"]) and (
        base == "revise" or base == "fact-review" and is_scene_plan(selected)
    ):
        context["approved_plan_hash"] = digest(selected) if selected is not None else None
    invocation = journal.invocation(command.run_id, stage)
    profile, prompts = load_assignment(
        generation,
        command.project_id,
        profile_ref,
        stage,
        {stage: context["prompt_ref"]} if invocation is None else {},
    )

    if invocation is None:
        body = _request(
            journal,
            command.run_id,
            manifest,
            materials,
            source,
            profile,
            prompts[stage],
            revision,
            references,
            recheck,
            audit,
        )
        invocation = journal.prepare(command.run_id, stage, body, context)
    issued = journal.execution.issued_request(invocation)
    saved = (
        issued[1]
        if issued
        else journal.read(RuntimeRef(record_kind="tool_execution", record_id=invocation["request_record_id"]))
    )
    if any(saved["context"].get(key) != value for key, value in context.items()):
        raise Conflict("independent_reading_binding_mismatch")
    if audit is not None and issued:
        from .reading_audit.lifecycle import verify_commission

        verify_commission(issued[0], saved["context"], audit)

    return Commission(
        source, invocation, profile, model, references, audit, recheck, revision, context, issued, saved
    )


def _request(
    journal, run_id, manifest, materials, source, profile, instructions, revision, references, recheck, audit
):
    from .research_annex import restore as restore_annex

    stage = source.stage
    contract = source_tool_contract.from_manifest(manifest)
    if source.base == "revise" and source_tool_contract.catalog_view(contract):
        restore_annex(journal, run_id, materials, manifest)
    return compile_reading_request(
        run_id,
        stage,
        profile,
        materials,
        instructions,
        revision.schema if revision else manifest["response_schemas"][stage],
        script=source.script,
        audience=reading_audience(materials.packet.assignment, manifest),
        readings=source.readings,
        decision=source.decision,
        approved_plan=source.approved_plan,
        projection_version=manifest["role_projection_version"],
        reference_catalog=references,
        prompt_cache_layout=prompt_cache.from_manifest(manifest),
        source_tool_contract=contract,
        source_instruction_variant=source_variant_for_request(manifest, stage),
        messages_tool_policy=tool_policy(manifest, stage),
        reader_response_transport=reader_transport.for_stage(manifest, stage),
        fact_context_contract=fact_context.from_manifest(manifest),
        plan_selection_contract=selection_from_manifest(manifest),
        author_plan_handoff=author_plan.from_manifest(manifest),
        author_source_excerpts=source_passages.from_manifest(manifest),
        revision_context_contract=revision_context_from_manifest(manifest),
        revision_comparison=recheck,
        reading_audit_context=audit.view if audit is not None else None,
        craft_reference=pinned_reference(manifest),
        **(revision.inputs if revision else {}),
    )
