"""One whole-episode role: compile pinned inputs, invoke, validate and commit its complete output."""

from dataclasses import dataclass
from uuid import uuid5

from pydantic import ValidationError

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import ArtifactRef, RuntimeRef
from podgen.domain.errors import ContractError
from podgen.runtime.models.provider_contracts import tool_policy
from podgen.writing import author_plan, prompt_cache, source_passages, story_planning
from podgen.writing.craft_reference import pinned_reference
from podgen.writing.model_references import CATALOG_KEY, run_references
from podgen.writing.plan_selection import from_manifest as selection_from_manifest
from podgen.writing.projection_versions import manifest_version, script_handoff

from . import author_material, source_tool_contract
from .compiler import COMPILER_VERSION, compile_request
from .contracts import RunFailure
from .profiles import load_assignment
from .review_repair import apply_anchor_repair, prepare_anchor_repair
from .scripts import script_view
from .usage import prior_attempt_usage
from .validation import RoleOutputError, validate_output


@dataclass(frozen=True)
class StageResult:
    """The record returned by a successful commit or a checked recovery."""

    record: dict
    ref: RuntimeRef
    input_tokens: int
    output_tokens_or_reservation: int
    declined: bool = False

    @property
    def output(self):
        return self.record["output"]


def execute_stage(
    stage,
    *,
    journal,
    gateway,
    generation,
    command,
    manifest,
    materials,
    outputs,
    records,
    totals,
    guard,
    repair_review_anchors=False,
    own_plan=None,
):
    references = (
        run_references(materials, manifest) if command.input_contract == "editorial-role-packets/1" else None
    )
    profile_ref = command.reviewer_profile_ref if stage == "review" else command.writer_profile_ref
    prompt_ref = ArtifactRef.model_validate(manifest["prompt_refs"][stage])
    profile, prompts = load_assignment(
        generation, command.project_id, profile_ref, stage, {stage: prompt_ref}
    )
    instructions = prompts[stage]
    if command.input_contract == "editorial-role-packets/1":
        from .research_annex import restore as restore_annex
        from .role_request import compile_role_request

        contract = source_tool_contract.from_manifest(manifest)
        if stage == "draft" and source_tool_contract.catalog_view(contract):
            restore_annex(journal, command.run_id, materials, manifest)
        body = compile_role_request(
            command.run_id,
            stage,
            profile,
            materials,
            instructions,
            manifest["response_schemas"][stage],
            projection_version=manifest_version(manifest),
            reference_catalog=references,
            prompt_cache_layout=prompt_cache.from_manifest(manifest),
            source_tool_contract=contract,
            messages_tool_policy=tool_policy(manifest, stage),
            plan_selection_contract=selection_from_manifest(manifest),
            author_plan_handoff=author_plan.from_manifest(manifest),
            author_source_excerpts=source_passages.from_manifest(manifest),
            story_planning=story_planning.from_manifest(manifest),
            craft_reference=pinned_reference(manifest),
            approved_plan=own_plan["accepted_plan"] if own_plan else None,
            draft=outputs.get("draft"),
            feedback=outputs.get("review"),
        )
    else:
        body = compile_request(
            command.run_id,
            stage,
            profile,
            materials.as_payload(),
            instructions,
            manifest["response_schemas"][stage],
            output_language=manifest.get("output_language"),
            draft=outputs.get("draft"),
            feedback=outputs.get("review"),
            own_plan=own_plan,
        )
    context = dict(
        manifest_ref=RuntimeRef(
            record_kind="context_assembly", record_id=uuid5(command.run_id, "manifest")
        ).model_dump(mode="json"),
        profile_ref=profile_ref.model_dump(mode="json"),
        prompt_ref=prompt_ref.model_dump(mode="json"),
        materials_hash=manifest["materials_hash"],
        compiler_version=COMPILER_VERSION,
        draft_ref=records.get("draft"),
        feedback_ref=records.get("review") if stage == "revise" else None,
    )
    if command.input_contract == "editorial-role-packets/1":
        context["role_input_contract"] = command.input_contract
        if "role_projection_version" in manifest:
            context["role_projection_version"] = manifest["role_projection_version"]
    if own_plan is not None:
        context.update(
            accepted_plan_ref=own_plan["accepted_plan_ref"],
            planning_clearance_ref=own_plan["planning_clearance_ref"],
        )
    if references is not None:
        context[CATALOG_KEY] = references.as_payload()
    if command.input_contract == "editorial-role-packets/1" and script_handoff(manifest_version(manifest)):
        selected = (
            own_plan["accepted_plan"]
            if own_plan
            else materials.fixed.plan.model_dump(mode="json")
            if materials.fixed
            else None
        )
        context["accepted_plan_hash"] = digest(selected) if selected is not None else None
    invocation = journal.invocation(command.run_id, stage)
    if invocation is None:
        invocation = journal.prepare(command.run_id, stage, body, context)
    if command.input_contract == "editorial-role-packets/1" and script_handoff(manifest_version(manifest)):
        saved = journal.read(
            RuntimeRef(record_kind="tool_execution", record_id=invocation["request_record_id"])
        )
        if any(saved["context"].get(key) != value for key, value in context.items()):
            raise ContractError("writing_request_binding_mismatch")
    if (
        stage == "review"
        and invocation["operation_kind"] == "role"
        and invocation["status"] == "validation_failed"
        and repair_review_anchors
    ):
        invocation = prepare_anchor_repair(
            journal,
            invocation,
            draft=outputs["draft"],
            draft_ref=records["draft"],
            guard=guard,
            manifest=manifest,
        )
    while True:
        prior = prior_attempt_usage(journal, invocation, profile, manifest=manifest)
        charged = dict(input=totals["input"] + prior["input"], output=totals["output"] + prior["output"])
        if invocation["status"] == "completed":
            record = journal.output(invocation)
            output = record["output"]
            break
        raw = gateway.invoke(
            invocation,
            profile,
            limits=command.limits,
            totals=charged,
            guard=guard,
            manifest_snapshot=manifest,
        )
        repair_choices = None
        try:
            if invocation["operation_kind"] == "anchor_repair":
                output, repair_choices = apply_anchor_repair(
                    journal, invocation, raw, draft=outputs["draft"], manifest=manifest
                )
            else:
                raw = author_material.unwrap(raw, stage, manifest.get("role_projection_version"))
                if isinstance(raw, author_material.MaterialRequest):
                    author_material.pause(
                        journal,
                        command,
                        invocation,
                        raw,
                        script_ref=records.get("draft"),
                        script=outputs.get("draft"),
                        totals=totals,
                        prior=prior,
                        profile=profile,
                    )
                output = validate_output(
                    stage, raw, speaker_labels=materials.speaker_labels, draft=outputs.get("draft")
                )
        except (RoleOutputError, ValidationError, ContractError, RunFailure) as error:
            details = (
                error.details
                if isinstance(error, RoleOutputError)
                else [{"code": getattr(error, "code", "invalid_anchor_choices")}]
            )
            journal.event(invocation, "output_validation_error", data={"details": details})
            invocation = journal.transition(invocation, "validation_failed")
            if stage == "review" and invocation["operation_kind"] == "role" and repair_review_anchors:
                invocation = prepare_anchor_repair(
                    journal,
                    invocation,
                    draft=outputs["draft"],
                    draft_ref=records["draft"],
                    guard=guard,
                    manifest=manifest,
                )
                continue
            raise RunFailure(
                getattr(error, "code", "role_output_validation_failed"),
                run_id=command.run_id,
                invocation_id=invocation["invocation_id"],
            ) from None
        break
    just_completed = invocation["status"] != "completed"
    if just_completed:
        previous = journal.output(journal.invocation(command.run_id, "draft")) if stage == "revise" else None
        record = dict(
            contract="writing-evaluation-output-v1",
            run_id=str(command.run_id),
            stage=stage,
            invocation_id=str(invocation["invocation_id"]),
            request_ref=RuntimeRef(
                record_kind="tool_execution", record_id=invocation["request_record_id"]
            ).model_dump(mode="json"),
            output=output,
            attempt_index=invocation["attempt_index"],
            parent_invocation_id=str(invocation["parent_invocation_id"])
            if invocation["parent_invocation_id"]
            else None,
            repair_choices=repair_choices,
            parent_script_ref=records.get("draft") if stage == "revise" else None,
            spoken_view=script_view(invocation["invocation_id"], output, previous)
            if stage != "review"
            else [],
            accepted_plan_ref=own_plan["accepted_plan_ref"] if own_plan is not None else None,
            semantic_acceptance=False,
            production_ready=False,
        )
        invocation = journal.complete(record)
    from .usage import attempt_usage

    used = attempt_usage(
        journal, invocation, profile.output_limit, manifest=manifest, just_completed=just_completed
    )
    return StageResult(
        record,
        RuntimeRef(record_kind="tool_execution", record_id=invocation["output_record_id"]),
        used["input"] + prior["input"],
        used["output"] + prior["output"],
    )
