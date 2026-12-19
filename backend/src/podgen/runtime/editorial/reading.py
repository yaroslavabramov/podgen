"""Two independent readings per script version and bounded rewrites."""

from dataclasses import dataclass

from pydantic import ValidationError

import podgen.runtime.editorial.drafting as author_material
from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.contracts.configuration import ModelProfile
from podgen.domain.errors import Conflict, ContractError
from podgen.runtime.editorial.contracts import RunFailure, run_manifest_ref
from podgen.runtime.editorial.drafting import (
    ReviewedScript,
    Revision,
    StageResult,
    execute_stage,
    script_content,
    script_view,
)
from podgen.runtime.editorial.outcome import RevisionInvocation, decide, verify_terminal
from podgen.runtime.editorial.outcome import prepare as prepare_revision
from podgen.runtime.editorial.profiles import stage_assignment
from podgen.runtime.editorial.reading_audit.source import AuditContext
from podgen.runtime.editorial.reading_audit.source import prepare as prepare_audit
from podgen.runtime.editorial.repairs import apply_review_repair, eligible, prepare_review_repair
from podgen.runtime.editorial.turns import REVIEW_REPAIRS, StageCompletion, prior_attempt_usage
from podgen.runtime.editorial.workflow import (
    VERSION,
    base_stage,
    load_unique_json,
    output_model,
    profile_for,
    repair_round,
    round_ref,
    round_stage,
)
from podgen.runtime.models import reader_transport
from podgen.runtime.models.provider_contracts import tool_policy
from podgen.runtime.requests import source_tool_contract
from podgen.runtime.requests.role_request import compile_reading_request
from podgen.writing import prompt_cache
from podgen.writing.craft_reference import pinned_reference
from podgen.writing.model_references import CATALOG_KEY, ModelReferences, run_references
from podgen.writing.reading_views import reading_audience
from podgen.writing.research_materials.fact_source_mode import (
    for_request as source_variant_for_request,
)
from podgen.writing.revision.context import from_manifest as revision_context_from_manifest
from podgen.writing.roles import WriteOutput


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
    if audit is None and base in ("reader-review", "fact-review"):
        raise ContractError("reading_audit_contract_required")
    model = output_model(
        stage,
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
        shortfall=(source.decision or {}).get("shortfall"),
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
        manifest_ref=run_manifest_ref(command.run_id).model_dump(mode="json"),
        materials_hash=manifest["materials_hash"],
    )
    if references is not None:
        context[CATALOG_KEY] = references.as_payload()
    if audit is not None:
        context["reading_audit"] = audit.binding
    if revision:
        context.update(revision.context)
    selected = approved_plan or (materials.fixed.plan.model_dump(mode="json") if materials.fixed else None)
    if base == "revise":
        context["approved_plan_hash"] = digest(selected) if selected is not None else None
    invocation, profile, prompts = stage_assignment(
        journal, generation, command, profile_ref, stage, context["prompt_ref"]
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
            audit,
        )
        invocation = journal.prepare_initial(command.run_id, stage, body, context)
    issued = journal.execution.issued_request(invocation)
    saved = (
        issued[1]
        if issued
        else journal.read(RuntimeRef(record_kind="tool_execution", record_id=invocation["request_record_id"]))
    )
    if any(saved["context"].get(key) != value for key, value in context.items()):
        raise Conflict("independent_reading_binding_mismatch")
    if audit is not None and issued:
        from podgen.runtime.editorial.reading_audit.lifecycle import verify_commission

        verify_commission(issued[0], saved["context"], audit)

    return Commission(source, invocation, profile, model, references, audit, revision, context, issued, saved)


def _request(
    journal, run_id, manifest, materials, source, profile, instructions, revision, references, audit
):
    from podgen.runtime.editorial.plans import restore as restore_annex

    stage = source.stage
    contract = manifest.get(source_tool_contract.KEY)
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
        revision_context_contract=revision_context_from_manifest(manifest),
        reading_audit_context=audit.view if audit is not None else None,
        craft_reference=pinned_reference(manifest),
        **(revision.inputs if revision else {}),
    )


def _parse(journal, invocation, raw, manifest, materials, commission):
    model, references = commission.model, commission.references
    script, base, audit = commission.source.script, commission.source.base, commission.audit
    load_unique_json(raw)
    repair_choices = None
    if invocation["operation_kind"] in REVIEW_REPAIRS:
        repaired, repair_choices = apply_review_repair(
            journal, invocation, raw, draft=script, manifest=manifest
        )
        parsed = model.model_validate(repaired)
    else:
        parsed = model.model_validate_json(raw)
    wire_output = parsed.model_dump(mode="json")
    if references is not None:
        parsed = model.model_validate(references.translate(wire_output, inbound=True))
    if audit is None and base == "fact-review" and manifest.get(source_tool_contract.KEY) is not None:
        from podgen.runtime.editorial.turns import successful_read_passages
        from podgen.writing.source_tools import resolve_review_reads

        parsed = model.model_validate(
            resolve_review_reads(
                parsed.model_dump(mode="json"),
                successful_read_passages(journal, invocation),
                materials,
            )
        )

    return parsed, wire_output, repair_choices


def _review(journal, invocation, parsed, materials, commission):
    source = commission.source
    base, script, stage = source.base, source.script, source.stage
    audit = commission.audit
    audit_report = None
    parsed.validate_against(WriteOutput.model_validate(script))
    expected = "script_only" if base == "reader-review" and audit.view["phase"] == "first" else "informed"
    if parsed.reading_mode != expected:
        raise ValueError("reading_access_mode_mismatch")
    if base == "fact-review" and any(
        set(finding.support_labels) - set(materials.material_catalog) for finding in parsed.findings
    ):
        raise ValueError("fact_finding_unknown_support_label")
    if parsed.recommendation == "needs_material" and not parsed.research_requests:
        raise ValueError("needs_material_requires_anchored_question")
    if audit is not None:
        from podgen.runtime.editorial.reading_audit.lifecycle import finalize

        normalized, audit_report = finalize(journal, invocation, parsed, audit, materials, script)
        from podgen.writing.reading_audit.registry import admitted_model

        parsed = admitted_model(stage).model_validate(normalized)

    return parsed, audit_report


def record_output(journal, command, invocation, raw, manifest, materials, commission: Commission):
    source = commission.source
    stage, base, script, script_ref = source.stage, source.base, source.script, source.script_ref
    revision, reviewed = commission.revision, source.reviewed
    parsed, wire_output, repair_choices = _parse(journal, invocation, raw, manifest, materials, commission)
    audit_report = None
    if revision:
        output, composition, revised = revision.apply(wire_output)
    else:
        if base in ("reader-review", "fact-review"):
            parsed, audit_report = _review(journal, invocation, parsed, materials, commission)
        elif {row.speaker for row in parsed.utterances} != set(materials.speaker_labels):
            raise ValueError("speaker_labels_mismatch")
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
        reading_refs=commission.context["reading_refs"],
        output=output,
        spoken_view=script_view(
            invocation["invocation_id"],
            output,
            reviewed.script if reviewed else journal.read(RuntimeRef.model_validate(script_ref)),
        )
        if base == "revise"
        else [],
        repair_choices=repair_choices,
        semantic_acceptance=False,
        production_ready=False,
    )
    if commission.references is not None or audit_report is not None:
        record["wire_output"] = wire_output
    if audit_report is not None:
        record["reading_audit"] = audit_report
    if revision:
        record.update(revision=revised, composition=composition, wire_output=wire_output)

    return record


def verify_record(journal, command, manifest, materials, commission, invocation, record, *, recovered):
    source = commission.source
    stage, script, script_ref = source.stage, source.script, source.script_ref
    saved, issued, audit = commission.saved, commission.issued, commission.audit
    if (
        record["run_id"] != str(command.run_id)
        or record["stage"] != stage
        or record["invocation_id"] != str(invocation["invocation_id"])
        or record["script_ref"] != script_ref
        or record["script_hash"] != digest(script)
        or record["reading_refs"] != commission.context["reading_refs"]
    ):
        raise Conflict("independent_reading_binding_mismatch")
    # The ordinary path just verified the commission and finalized the evidence.
    # Recovered and repaired attempts must prove their original request lineage.
    if invocation["invocation_id"] != commission.invocation["invocation_id"]:
        saved = journal.read(
            RuntimeRef(record_kind="tool_execution", record_id=invocation["request_record_id"])
        )
        issued = None
    if not issued and audit is not None:
        from podgen.runtime.editorial.reading_audit.lifecycle import verify_saved as verify_audit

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

    if recovered and commission.revision:
        commission.revision.verify(record)
    return issued


@dataclass(frozen=True)
class ReadingResult(StageResult):
    revision: Revision | None = None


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
    repair_review_references=False,
    active=None,
    reviewed=None,
):

    source = ReadingInput(
        stage, script, script_ref, readings, reading_refs, decision, approved_plan, active, reviewed
    )
    assignment = prepare(journal, generation, command, manifest, materials, source)
    invocation, profile = assignment.invocation, assignment.profile
    can_repair = repair_review_references and source.base in ("reader-review", "fact-review")

    def repair(attempt):
        return prepare_review_repair(
            journal, attempt, draft=script, draft_ref=script_ref, guard=guard, manifest=manifest
        )

    if can_repair and eligible(invocation, manifest):
        invocation = repair(invocation)
    replaying_completed = invocation["status"] == "completed"
    while True:
        prior = prior_attempt_usage(journal, invocation, profile, manifest=manifest)
        if invocation["status"] == "completed":
            record = journal.output(invocation)
            break
        completion = StageCompletion(journal, invocation)
        raw = gateway.invoke(
            invocation,
            profile,
            limits=command.limits,
            totals={key: totals[key] + prior[key] for key in totals},
            guard=guard,
            manifest_snapshot=manifest,
            completion=completion,
        )
        try:
            raw = author_material.unwrap(raw, stage, manifest.get("role_projection_version"))
            if isinstance(raw, author_material.MaterialRequest):
                if command.editorial_terminal_cut:
                    raise ValueError("terminal_cut_requires_delete_or_decline")
                completion.persist()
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

            record = record_output(journal, command, invocation, raw, manifest, materials, assignment)
        except (ValidationError, ValueError, ContractError) as error:
            invocation = completion.reject(code=str(error))

            if can_repair and eligible(invocation, manifest):
                invocation = repair(invocation)
                continue
            raise RunFailure(
                "independent_reading_output_invalid",
                run_id=command.run_id,
                invocation_id=invocation["invocation_id"],
            ) from None
        invocation = completion.accept(record)
        break

    issued = verify_record(
        journal, command, manifest, materials, assignment, invocation, record, recovered=replaying_completed
    )
    from podgen.runtime.editorial.turns import attempt_usage

    used = attempt_usage(journal, invocation, profile.output_limit, manifest=manifest)
    result = StageResult(
        record,
        RuntimeRef(record_kind="tool_execution", record_id=invocation["output_record_id"]),
        used["input"] + prior["input"],
        used["output"] + prior["output"],
        declined=bool(assignment.revision and record["revision"]["application"].get("decline_reason")),
    )
    handoff = None
    if reviewed is not None and issued and manifest.get("reading_audit_contract") is not None:
        from podgen.runtime.editorial.turns import request_payload

        handoff = Revision(reviewed, result, request_payload(issued[0]))
    return ReadingResult(
        result.record,
        result.ref,
        result.input_tokens,
        result.output_tokens_or_reservation,
        result.declined,
        handoff,
    )


def execute_reading_cycle(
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
    own_plan,
    repair_review_references=False,
):
    common = dict(
        journal=journal,
        gateway=gateway,
        generation=generation,
        command=command,
        manifest=manifest,
        materials=materials,
        totals=totals,
        guard=guard,
    )
    from podgen.runtime.editorial.outcome import KEY, offset, seed

    continuing = KEY in manifest

    def rewrite(index, script, script_ref, readings, refs, decision, reviewed=None):
        stage = round_stage("revise", index)
        guard.checkpoint()
        result = execute_reading_stage(
            stage,
            **common,
            script=script,
            script_ref=script_ref,
            readings=readings,
            reading_refs=refs,
            reviewed=reviewed,
            decision=decision,
            approved_plan=own_plan["accepted_plan"] if own_plan else None,
        )
        if result.declined:
            raise RunFailure("terminal_editorial_cut_declined", run_id=command.run_id)
        outputs[stage], records[stage] = result.output, result.ref.model_dump(mode="json")
        totals["input"] += result.input_tokens
        totals["output"] += result.output_tokens_or_reservation
        return result.record, records[stage], result.revision

    active = None
    if continuing:
        totals.update(manifest[KEY]["inherited_usage"])
        script, script_ref, readings, refs = seed(journal, manifest)
        outputs["draft"], records["draft"] = script, script_ref
        decision, _ = decide(manifest, 0, readings, script)
        script_record, script_ref, active = rewrite(1, script, script_ref, readings, refs, decision)
        script = script_record["output"]
    elif command.initial_script_ref is not None:
        script_record = journal.repo.get_runtime(command.project_id, command.initial_script_ref)
        script = script_content(script_record, materials.speaker_labels)
        script_ref = command.initial_script_ref.model_dump(mode="json")
        if digest(script) != manifest["initial_script_hash"]:
            raise RunFailure("initial_script_changed", run_id=command.run_id)
        outputs["draft"], records["draft"] = script, script_ref
    else:
        if command.recording is not None:
            from podgen.runtime.editorial.recording import execute_recording

            initial = execute_recording(**common, own_plan=own_plan)
        else:
            initial = execute_stage("draft", **common, outputs=outputs, records=records, own_plan=own_plan)
        script_record = initial.record
        script, script_ref = initial.output, initial.ref.model_dump(mode="json")
        outputs["draft"], records["draft"] = script, script_ref
        totals["input"] += initial.input_tokens
        totals["output"] += initial.output_tokens_or_reservation
    rounds = []
    repair = repair_round(manifest["command"])
    for index in range(1 if continuing else 0, (repair or command.max_script_revisions) + 1):
        readings, refs, reports = {}, {}, {}
        for origin, base in (("reader", "reader-review"), ("fact", "fact-review")):
            guard.checkpoint()
            stage = round_stage(base, index)
            result = execute_reading_stage(
                stage,
                **common,
                script=script,
                script_ref=script_ref,
                approved_plan=own_plan["accepted_plan"] if origin == "fact" and own_plan else None,
                repair_review_references=repair_review_references,
                active=active,
            )
            reports[origin] = result
            readings[origin], refs[origin] = result.output, result.ref.model_dump(mode="json")
            outputs[stage], records[stage] = result.output, refs[origin]
            totals["input"] += result.input_tokens
            totals["output"] += result.output_tokens_or_reservation
        decision, status = decide(manifest, index, readings, script)
        round_record = dict(
            contract="independent-reading-round/1",
            review_workflow=VERSION,
            run_id=str(command.run_id),
            index=index,
            script_ref=script_ref,
            script_hash=digest(script),
            reading_refs=refs,
            decision=decision,
        )
        if continuing:
            round_record["global_revision_index"] = offset(manifest) + index
        ref = round_ref(command.run_id, index)
        rounds.append(ref.model_dump(mode="json"))
        if status is not None:
            outcome = dict(
                contract="independent-reading-outcome/1",
                review_workflow=VERSION,
                run_id=str(command.run_id),
                status=status,
                script_ref=script_ref,
                script_hash=digest(script),
                reading_refs=refs,
                rounds=rounds,
                output_refs=dict(records),
                token_usage_or_reservation=dict(totals),
                output=script,
                semantic_acceptance=False,
                production_ready=False,
            )
            if gap := decision.get("shortfall"):
                outcome["shortfall"] = gap
            if continuing:
                from podgen.runtime.editorial.continuation import split_usage

                outcome.update(
                    revisions_completed=offset(manifest) + index,
                    max_total_revisions=manifest[KEY]["max_total_revisions"],
                    usage_ledger=split_usage(manifest, totals),
                )
            from podgen.runtime.editorial.outcome import complete

            verify_terminal(manifest, index, round_record, outcome, script_record, status)
            return complete(journal, command.run_id, manifest, outcome, round_record)
        journal.record(round_record, record_id=ref.record_id)
        reviewed = ReviewedScript(script_ref, script_record, reports)
        script_record, script_ref, active = rewrite(
            index + 1, script, script_ref, readings, refs, decision, reviewed
        )
        script = script_record["output"]
