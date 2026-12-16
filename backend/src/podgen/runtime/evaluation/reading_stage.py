"""One immutable reading/rewrite invocation, bound to the exact full script and source readings."""

from uuid import uuid5

from pydantic import ValidationError

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict, ContractError
from podgen.runtime.evaluation import author_material, local_readmission, source_tool_contract
from podgen.runtime.models import reader_transport
from podgen.runtime.models.provider_contracts import tool_policy
from podgen.writing import author_plan, fact_context, prompt_cache, source_passages
from podgen.writing.craft_reference import pinned_reference
from podgen.writing.model_references import CATALOG_KEY, run_references
from podgen.writing.plan_selection import from_manifest as selection_from_manifest
from podgen.writing.projection_versions import script_handoff
from podgen.writing.reading_views import reading_audience
from podgen.writing.research_materials.fact_source_mode import (
    for_request as source_variant_for_request,
)
from podgen.writing.revision import verification
from podgen.writing.revision.context import from_manifest as revision_context_from_manifest
from podgen.writing.roles import WriteOutput

from .contracts import RunFailure
from .profiles import load_assignment
from .reading_workflow import VERSION, base_stage
from .review_repair import apply_anchor_repair, prepare_anchor_repair
from .revision_invocation import prepare as prepare_revision
from .role_request import compile_reading_request
from .scripts import script_view
from .stage import StageResult
from .usage import prior_attempt_usage
from .validation import load_unique_json
from .workflow import output_model, profile_for


def execute_reading_stage(
    stage,
    *,
    journal,
    gateway,
    generation,
    command,
    manifest,
    materials,
    totals,
    guard,
    script,
    script_ref,
    readings=None,
    reading_refs=None,
    decision=None,
    approved_plan=None,
    repair_review_anchors=False,
):
    from .research_annex import restore as restore_annex

    references = run_references(materials, manifest)
    base = base_stage(stage)
    from .reading_audit.source import prepare as prepare_audit

    with journal.read_operation():
        audit = prepare_audit(journal, command.run_id, stage, manifest, materials, script, script_ref)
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
        readings=readings,
        reading_refs=reading_refs,
        speakers=materials.speaker_labels,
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
        contract = source_tool_contract.from_manifest(manifest)
        if base == "revise" and source_tool_contract.catalog_view(contract):
            restore_annex(journal, command.run_id, materials, manifest)
        instructions = prompts[stage]
        body = compile_reading_request(
            command.run_id,
            stage,
            profile,
            materials,
            instructions,
            revision.schema if revision else manifest["response_schemas"][stage],
            script=script,
            audience=reading_audience(materials.packet.assignment, manifest),
            readings=readings,
            decision=decision,
            approved_plan=approved_plan,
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
        invocation = journal.prepare(command.run_id, stage, body, context)
    issued = journal.execution.issued_request(invocation)
    saved = (
        issued[1]
        if issued
        else journal.read(RuntimeRef(record_kind="tool_execution", record_id=invocation["request_record_id"]))
    )
    original = invocation["invocation_id"]
    if any(saved["context"].get(key) != value for key, value in context.items()):
        raise Conflict("independent_reading_binding_mismatch")
    if audit is not None and issued:
        from .reading_audit.lifecycle import verify_commission

        verify_commission(issued[0], saved["context"], audit)
    if (
        invocation["status"] == "validation_failed"
        and invocation["operation_kind"] == "role"
        and base in ("reader-review", "fact-review")
        and repair_review_anchors
    ):
        invocation = prepare_anchor_repair(
            journal, invocation, draft=script, draft_ref=script_ref, guard=guard, manifest=manifest
        )
    replaying_completed = invocation["status"] == "completed"
    while True:
        prior = prior_attempt_usage(journal, invocation, profile, manifest=manifest)
        if invocation["status"] == "completed":
            record = journal.output(invocation)
            break
        if invocation["attempt_kind"] == local_readmission.KIND:
            raw = local_readmission.saved_output(journal, invocation)
        else:
            raw = gateway.invoke(
                invocation,
                profile,
                limits=command.limits,
                totals={key: totals[key] + prior[key] for key in totals},
                guard=guard,
                manifest_snapshot=manifest,
            )
        try:
            raw = author_material.unwrap(raw, stage, manifest.get("role_projection_version"))
            if isinstance(raw, author_material.MaterialRequest):
                if command.editorial_terminal_cut:
                    raise ValueError("terminal_cut_requires_delete_or_decline")
                author_material.pause(
                    journal,
                    command,
                    invocation,
                    raw,
                    script_ref=script_ref,
                    script=script,
                    totals=totals,
                    prior=prior,
                    profile=profile,
                )
            load_unique_json(raw)
            repair_choices = None
            if invocation["operation_kind"] == "anchor_repair":
                repaired, repair_choices = apply_anchor_repair(
                    journal, invocation, raw, draft=script, manifest=manifest
                )
                parsed = model.model_validate(repaired)
            else:
                parsed = model.model_validate_json(raw)
            wire_output = parsed.model_dump(mode="json")
            if references is not None:
                parsed = model.model_validate(references.translate(wire_output, inbound=True))
            if (
                audit is None
                and base == "fact-review"
                and source_tool_contract.from_manifest(manifest) is not None
            ):
                from podgen.writing.source_tools import resolve_review_reads

                from .source_tool_trace import successful_read_passages

                parsed = model.model_validate(
                    resolve_review_reads(
                        parsed.model_dump(mode="json"),
                        successful_read_passages(journal, invocation),
                        materials,
                    )
                )
            revised = None
            audit_report = None
            if revision:
                output, composition, revised = revision.apply(wire_output)
            elif base in ("reader-review", "fact-review"):
                parsed.validate_against(WriteOutput.model_validate(script))
                if recheck is not None:
                    parsed.verify_assignments(recheck)
                expected = (
                    "script_only"
                    if base == "reader-review"
                    and recheck is None
                    and (audit is None or audit.view["phase"] == "first")
                    else "informed"
                )
                if parsed.reading_mode != expected:
                    raise ValueError("reading_access_mode_mismatch")
                if base == "fact-review" and any(
                    set(finding.support_labels) - set(materials.material_catalog)
                    for finding in parsed.findings
                ):
                    raise ValueError("fact_finding_unknown_support_label")
                if parsed.recommendation == "needs_material" and not parsed.research_requests:
                    raise ValueError("needs_material_requires_anchored_question")
                if audit is not None:
                    from .reading_audit.lifecycle import finalize

                    normalized, audit_report = finalize(journal, invocation, parsed, audit, materials, script)
                    from podgen.writing.reading_audit.registry import model as admitted_model

                    parsed = admitted_model(stage).model_validate(normalized)
            elif {row.speaker for row in parsed.utterances} != set(materials.speaker_labels):
                raise ValueError("speaker_labels_mismatch")
        except (ValidationError, ValueError, ContractError) as error:
            journal.event(invocation, "output_validation_error", data={"code": str(error)})
            invocation = journal.transition(invocation, "validation_failed")
            if (
                base in ("reader-review", "fact-review")
                and invocation["operation_kind"] == "role"
                and repair_review_anchors
                and not (
                    audit is not None and isinstance(error, ContractError) and error.code.startswith("audit_")
                )
            ):
                invocation = prepare_anchor_repair(
                    journal, invocation, draft=script, draft_ref=script_ref, guard=guard, manifest=manifest
                )
                continue
            raise RunFailure(
                "independent_reading_output_invalid",
                run_id=command.run_id,
                invocation_id=invocation["invocation_id"],
            ) from None
        if not revision:
            output = parsed.model_dump(mode="json")
        record = dict(
            contract="independent-reading-output/1",
            run_id=str(command.run_id),
            stage=stage,
            invocation_id=str(invocation["invocation_id"]),
            request_ref=RuntimeRef(
                record_kind="tool_execution", record_id=invocation["request_record_id"]
            ).model_dump(mode="json"),
            script_ref=script_ref,
            script_hash=digest(script),
            reading_refs=context["reading_refs"],
            output=output,
            spoken_view=script_view(
                invocation["invocation_id"], output, journal.read(RuntimeRef.model_validate(script_ref))
            )
            if base == "revise"
            else [],
            repair_choices=repair_choices,
            semantic_acceptance=False,
            production_ready=False,
        )
        if references is not None or audit_report is not None:
            record["wire_output"] = wire_output
        if audit_report is not None:
            record["reading_audit"] = audit_report
        if revision:
            record.update(revision=revised, composition=composition, wire_output=wire_output)
        invocation = journal.complete(record)
        break
    if (
        record["run_id"] != str(command.run_id)
        or record["stage"] != stage
        or record["invocation_id"] != str(invocation["invocation_id"])
        or record["script_ref"] != script_ref
        or record["script_hash"] != digest(script)
        or record["reading_refs"] != context["reading_refs"]
    ):
        raise Conflict("independent_reading_binding_mismatch")
    # The ordinary path just verified the commission and finalized the evidence.
    # Recovered and repaired attempts must prove their original request lineage.
    if invocation["invocation_id"] != original:
        saved = journal.read(
            RuntimeRef(record_kind="tool_execution", record_id=invocation["request_record_id"])
        )
        issued = None
    if not issued and audit is not None:
        from .reading_audit.lifecycle import verify_saved as verify_audit

        verify_audit(
            journal,
            command.run_id,
            stage,
            manifest,
            materials,
            script,
            script_ref,
            invocation,
            saved["context"],
            record,
        )
    if recheck is not None:
        try:
            recheck_source.verify_saved(
                journal,
                command.run_id,
                stage,
                script_ref,
                script,
                invocation,
                saved["context"],
                record["output"],
                version=recheck_pin,
            )
        except (ValidationError, ValueError, ContractError):
            raise RunFailure(
                "independent_reading_output_invalid",
                run_id=command.run_id,
                invocation_id=invocation["invocation_id"],
            ) from None
    if revision:
        revision.verify(record)
    from .usage import attempt_usage

    used = attempt_usage(
        journal, invocation, profile.output_limit, manifest=manifest, just_completed=not replaying_completed
    )
    return StageResult(
        record,
        RuntimeRef(record_kind="tool_execution", record_id=invocation["output_record_id"]),
        used["input"] + prior["input"],
        used["output"] + prior["output"],
        declined=bool(revision and record["revision"]["application"].get("decline_reason")),
    )
