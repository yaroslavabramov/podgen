"""One separately archived planning call, bound to an exact candidate and complete allowed sources."""

from uuid import uuid5

from pydantic import ValidationError

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import ArtifactRef, RuntimeRef
from podgen.domain.errors import ContractError
from podgen.runtime.models.provider_contracts import tool_policy
from podgen.writing import prompt_cache, story_planning
from podgen.writing.model_references import CATALOG_KEY, run_references
from podgen.writing.planning_duration import from_manifest as duration_from_manifest
from podgen.writing.projection_versions import manifest_version

from . import source_tool_contract
from .compiler import response_request
from .contracts import RunFailure
from .plan_editing import stage as editing
from .plan_target_recovery import apply_plan_target_repair
from .planning_response import interpret_response, validate_planning
from .profiles import load_profile
from .stage import StageResult
from .usage import prior_attempt_usage
from .validation import load_unique_json
from .workflow import profile_for

__all__ = ["execute_planning_stage", "validate_planning"]


_LOAD_REFERENCES = object()


def _legacy_payload(stage, materials, manifest, candidate, candidate_ref, candidate_hash, review, review_ref):
    payload = dict(
        contract="own-plan-evaluation-v1",
        stage=stage,
        plan_mode="own-plan",
        author_materials=materials.as_payload(),
        output_language=manifest["output_language"],
    )
    if candidate is not None:
        payload.update(
            candidate_plan=candidate, candidate_plan_ref=candidate_ref, candidate_plan_hash=candidate_hash
        )
        if (
            stage.startswith("plan-review")
            and manifest.get("plan_review_target_catalog") == "planning-output-pointers-v1"
        ):
            from podgen.writing.plan_targets import allowed_review_targets

            payload.update(
                review_target_root="PlanningOutput inside candidate_plan; omit the enclosing /candidate_plan prefix.",
                allowed_review_targets=allowed_review_targets(candidate),
            )
    if review is not None:
        payload.update(plan_review=review, plan_review_ref=review_ref)
    return payload


def execute_planning_stage(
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
    candidate=None,
    candidate_ref=None,
    review=None,
    review_ref=None,
    editorial_inputs=None,
    dependencies=None,
    references=_LOAD_REFERENCES,
):
    from podgen.writing.plan_editing import DEDICATED, POLISH, contract

    editorial_inputs = editorial_inputs or {}
    if references is _LOAD_REFERENCES:
        references = (
            run_references(materials, manifest)
            if command.input_contract == "editorial-role-packets/1"
            else None
        )
    candidate_hash = digest(candidate) if candidate is not None else None
    profile_ref = profile_for(command, stage)
    profile = load_profile(generation, command.project_id, profile_ref, stage)
    context = dict(
        manifest_ref=RuntimeRef(
            record_kind="context_assembly", record_id=uuid5(command.run_id, "manifest")
        ).model_dump(mode="json"),
        profile_ref=profile_ref.model_dump(mode="json"),
        prompt_ref=manifest["prompt_refs"][stage],
        materials_hash=manifest["materials_hash"],
        candidate_plan_ref=candidate_ref,
        candidate_plan_hash=candidate_hash,
        plan_review_ref=review_ref,
    )
    if command.plan_editorial_policy and (editorial_inputs or dependencies):
        context["plan_editing"] = {"dependencies": dependencies or {}, "input_hash": digest(editorial_inputs)}
    if command.input_contract == "editorial-role-packets/1":
        context["role_input_contract"] = command.input_contract
        if "role_projection_version" in manifest:
            context["role_projection_version"] = manifest["role_projection_version"]
    if references is not None:
        context[CATALOG_KEY] = references.as_payload()
    invocation = journal.invocation(command.run_id, stage)
    if invocation is None:
        prompt = generation.get(
            command.project_id, ArtifactRef.model_validate(manifest["prompt_refs"][stage])
        )
        schema = manifest["response_schemas"][stage]
        if command.plan_editorial_policy:
            schema = contract.bind(stage, schema, editorial_inputs)
        if command.plan_editorial_policy and stage in DEDICATED:
            body = editing.request(
                command.run_id,
                stage,
                profile,
                manifest["output_language"],
                candidate,
                prompt.payload["template"],
                schema,
                editorial_inputs,
                references,
                tool_policy(manifest, stage),
            )
        elif command.input_contract == "editorial-role-packets/1":
            from .role_request import compile_role_request

            body = compile_role_request(
                command.run_id,
                stage,
                profile,
                materials,
                prompt.payload["template"],
                schema,
                projection_version=manifest_version(manifest),
                reference_catalog=references,
                prompt_cache_layout=prompt_cache.from_manifest(manifest),
                planning_duration_contract=duration_from_manifest(manifest),
                story_planning=story_planning.from_manifest(manifest),
                source_tool_contract=source_tool_contract.from_manifest(manifest),
                messages_tool_policy=tool_policy(manifest, stage),
                candidate=candidate,
                plan_review=review,
                plan_revision_check=editorial_inputs.get("revision_check"),
            )
        else:
            body = response_request(
                command.run_id,
                stage,
                profile,
                _legacy_payload(
                    stage, materials, manifest, candidate, candidate_ref, candidate_hash, review, review_ref
                ),
                prompt.payload["template"],
                schema,
                messages_tool_policy=tool_policy(manifest, stage),
            )
        invocation = journal.prepare(command.run_id, stage, body, context)
    saved_request = journal.read(
        RuntimeRef(record_kind="tool_execution", record_id=invocation["request_record_id"])
    )
    if saved_request["context"] != context:
        raise ContractError("planning_request_binding_mismatch")
    prior = prior_attempt_usage(journal, invocation, profile)
    charged = {key: totals[key] + prior[key] for key in ("input", "output")}
    if invocation["status"] != "completed":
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
            reply = load_unique_json(raw)
            if invocation["operation_kind"] == "plan_target_repair":
                parsed, repair_choices = apply_plan_target_repair(
                    journal, invocation, raw, candidate=candidate, candidate_ref=candidate_ref
                )
                reply = parsed.model_dump(mode="json")
            wire_output, output = interpret_response(
                stage, reply, command, manifest, materials, references, candidate, editorial_inputs
            )
        except (ValidationError, ValueError, ContractError) as error:
            journal.event(
                invocation,
                "output_validation_error",
                data={"code": getattr(error, "code", "planning_output_validation_failed")},
            )
            journal.transition(invocation, "validation_failed")
            raise RunFailure(
                getattr(error, "code", "planning_output_validation_failed"),
                run_id=command.run_id,
                invocation_id=invocation["invocation_id"],
            ) from None
        record = dict(
            contract="writing-evaluation-output-v1",
            run_id=str(command.run_id),
            stage=stage,
            invocation_id=str(invocation["invocation_id"]),
            request_ref=RuntimeRef(
                record_kind="tool_execution", record_id=invocation["request_record_id"]
            ).model_dump(mode="json"),
            output=output,
            repair_choices=repair_choices,
            candidate_plan_ref=candidate_ref,
            candidate_plan_hash=candidate_hash,
            plan_review_ref=review_ref,
            candidate_id=str(uuid5(invocation["invocation_id"], "plan-candidate"))
            if stage in ("plan", "plan-revise", POLISH)
            else None,
            semantic_acceptance=False,
            production_ready=False,
        )
        if dependencies:
            record["review_dependencies"] = dependencies
        if command.plan_editorial_policy and wire_output != reply:
            record["editorial_reply"] = reply
        if references is not None:
            record["wire_output"] = wire_output
        output_ref = journal.record(record, record_id=uuid5(invocation["invocation_id"], "output"))
        invocation = journal.transition(invocation, "completed", output_ref=output_ref)
    else:
        record = journal.output(invocation)
        if (
            record.get("candidate_plan_ref") != candidate_ref
            or record.get("candidate_plan_hash") != candidate_hash
            or record.get("plan_review_ref") != review_ref
        ):
            raise ContractError("planning_output_binding_mismatch")
    return StageResult(
        record["output"],
        RuntimeRef(record_kind="tool_execution", record_id=invocation["output_record_id"]),
        (invocation["input_tokens"] or 0) + prior["input"],
        (invocation["output_tokens"] if invocation["output_tokens"] is not None else profile.output_limit)
        + prior["output"],
    )
