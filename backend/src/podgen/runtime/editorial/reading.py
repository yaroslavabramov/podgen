"""Two independent readings per script version and bounded rewrites."""

from dataclasses import dataclass
from functools import cached_property

import podgen.runtime.editorial.drafting as author_material
from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import ContractError
from podgen.runtime.editorial.continuation import split_usage
from podgen.runtime.editorial.contracts import RunFailure, run_manifest_ref
from podgen.runtime.editorial.drafting import (
    ReviewedScript,
    Revision,
    StageResult,
    execute_stage,
    script_content,
    script_view,
)
from podgen.runtime.editorial.outcome import (
    KEY,
    complete,
    decide,
    offset,
    seed,
    verify_terminal,
)
from podgen.runtime.editorial.outcome import prepare as prepare_revision
from podgen.runtime.editorial.reading_audit.lifecycle import finalize
from podgen.runtime.editorial.reading_audit.source import prepare as prepare_audit
from podgen.runtime.editorial.recording import execute_recording
from podgen.runtime.editorial.repairs import apply_review_repair, eligible, prepare_review_repair
from podgen.runtime.editorial.turns import (
    REVIEW_REPAIRS,
)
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
from podgen.writing.model_references import CATALOG_KEY, run_references
from podgen.writing.reading_audit.registry import admitted_model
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


class Commission:
    """What one reading or rewrite is commissioned on. Each part is prepared when first needed."""

    def __init__(self, journal, command, manifest, materials, source):
        self.journal, self.command, self.manifest = journal, command, manifest
        self.materials, self.source = materials, source

    @cached_property
    def references(self):
        return run_references(self.materials, self.manifest)

    @cached_property
    def audit(self):
        source = self.source
        with self.journal.read_operation():
            audit = prepare_audit(
                self.journal,
                self.command.run_id,
                source.stage,
                self.manifest,
                self.materials,
                source.script,
                source.script_ref,
                active=source.active,
            )
        if audit is None and source.base in ("reader-review", "fact-review"):
            raise ContractError("reading_audit_contract_required")
        return audit

    @cached_property
    def revision(self):
        source, materials = self.source, self.materials
        return prepare_revision(
            self.journal,
            source.stage,
            self.manifest,
            script=source.script,
            script_ref=source.script_ref,
            readings=source.readings,
            reading_refs=source.reading_refs,
            speakers=materials.speaker_labels,
            reviewed=source.reviewed,
            shortfall=(source.decision or {}).get("shortfall"),
            approved_plan=source.approved_plan
            or (materials.fixed.plan.model_dump(mode="json") if materials.fixed else None),
        )

    @property
    def model(self):
        return self.revision.model if self.revision else output_model(self.source.stage)

    @property
    def reading_refs(self):
        return self.source.reading_refs if self.source.base == "revise" else None

    def context(self):
        source, manifest, command = self.source, self.manifest, self.command
        context = dict(
            review_workflow=VERSION,
            role_projection_version=manifest["role_projection_version"],
            role_input_contract=command.input_contract,
            script_ref=source.script_ref,
            script_hash=digest(source.script),
            reading_refs=self.reading_refs,
            profile_ref=profile_for(command, source.stage).model_dump(mode="json"),
            prompt_ref=manifest["prompt_refs"][source.stage],
            manifest_ref=run_manifest_ref(command.run_id).model_dump(mode="json"),
            materials_hash=manifest["materials_hash"],
        )
        if self.references is not None:
            context[CATALOG_KEY] = self.references.as_payload()
        if self.audit is not None:
            context["reading_audit"] = self.audit.binding
        if self.revision:
            context.update(self.revision.context)
        if source.base == "revise":
            selected = source.approved_plan or (
                self.materials.fixed.plan.model_dump(mode="json") if self.materials.fixed else None
            )
            context["approved_plan_hash"] = digest(selected) if selected is not None else None
        return context

    def request(self, profile, instructions):
        from podgen.runtime.editorial.plans import restore as restore_annex

        source, manifest, materials, revision = self.source, self.manifest, self.materials, self.revision
        contract = manifest.get(source_tool_contract.KEY)
        if source.base == "revise" and source_tool_contract.catalog_view(contract):
            restore_annex(self.journal, self.command.run_id, materials, manifest)
        return compile_reading_request(
            self.command.run_id,
            source.stage,
            profile,
            materials,
            instructions,
            revision.schema if revision else manifest["response_schemas"][source.stage],
            script=source.script,
            audience=reading_audience(materials.packet.assignment, manifest),
            readings=source.readings,
            decision=source.decision,
            approved_plan=source.approved_plan,
            projection_version=manifest["role_projection_version"],
            reference_catalog=self.references,
            prompt_cache_layout=prompt_cache.from_manifest(manifest),
            source_tool_contract=contract,
            source_instruction_variant=source_variant_for_request(manifest, source.stage),
            messages_tool_policy=tool_policy(manifest, source.stage),
            reader_response_transport=reader_transport.for_stage(manifest, source.stage),
            revision_context_contract=revision_context_from_manifest(manifest),
            reading_audit_context=self.audit.view if self.audit is not None else None,
            craft_reference=pinned_reference(manifest),
            **(revision.inputs if revision else {}),
        )

    def _parse(self, invocation, raw):
        model, references, journal = self.model, self.references, self.journal
        load_unique_json(raw)
        repair_choices = None
        if invocation["operation_kind"] in REVIEW_REPAIRS:
            repaired, repair_choices = apply_review_repair(
                journal, invocation, raw, draft=self.source.script, manifest=self.manifest
            )
            parsed = model.model_validate(repaired)
        else:
            parsed = model.model_validate_json(raw)
        wire_output = parsed.model_dump(mode="json")
        if references is not None:
            parsed = model.model_validate(references.translate(wire_output, inbound=True))
        return parsed, wire_output, repair_choices

    def _review(self, invocation, parsed):
        source, materials, audit = self.source, self.materials, self.audit
        parsed.validate_against(WriteOutput.model_validate(source.script))
        expected = (
            "script_only" if source.base == "reader-review" and audit.view["phase"] == "first" else "informed"
        )
        if parsed.reading_mode != expected:
            raise ValueError("reading_access_mode_mismatch")
        if source.base == "fact-review" and any(
            set(finding.support_labels) - set(materials.material_catalog) for finding in parsed.findings
        ):
            raise ValueError("fact_finding_unknown_support_label")
        if parsed.recommendation == "needs_material" and not parsed.research_requests:
            raise ValueError("needs_material_requires_anchored_question")
        normalized, audit_report = finalize(self.journal, invocation, parsed, audit, materials, source.script)
        return admitted_model(source.stage).model_validate(normalized), audit_report

    def parse(self, invocation, raw):
        source, revision = self.source, self.revision
        parsed, wire_output, repair_choices = self._parse(invocation, raw)
        audit_report = None
        if revision:
            output, composition, revised = revision.apply(wire_output)
        else:
            if source.base in ("reader-review", "fact-review"):
                parsed, audit_report = self._review(invocation, parsed)
            elif {row.speaker for row in parsed.utterances} != set(self.materials.speaker_labels):
                raise ValueError("speaker_labels_mismatch")
            output = parsed.model_dump(mode="json")
        reviewed = source.reviewed
        record = dict(
            contract="independent-reading-output/1",
            run_id=str(self.command.run_id),
            stage=source.stage,
            invocation_id=str(invocation["invocation_id"]),
            request_ref=RuntimeRef(
                record_kind="tool_execution", record_id=invocation["request_record_id"]
            ).model_dump(mode="json"),
            script_ref=source.script_ref,
            script_hash=digest(source.script),
            reading_refs=self.reading_refs,
            output=output,
            spoken_view=script_view(
                invocation["invocation_id"],
                output,
                reviewed.script
                if reviewed
                else self.journal.read(RuntimeRef.model_validate(source.script_ref)),
            )
            if source.base == "revise"
            else [],
            repair_choices=repair_choices,
            semantic_acceptance=False,
            production_ready=False,
        )
        if self.references is not None or audit_report is not None:
            record["wire_output"] = wire_output
        if audit_report is not None:
            record["reading_audit"] = audit_report
        if revision:
            record.update(revision=revised, composition=composition, wire_output=wire_output)
        return record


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
    from podgen.runtime.editorial import step

    source = ReadingInput(
        stage, script, script_ref, readings, reading_refs, decision, approved_plan, active, reviewed
    )
    commission = Commission(journal, command, manifest, materials, source)
    repair = None
    if repair_review_references and source.base in ("reader-review", "fact-review"):

        def repair(attempt):
            if not eligible(attempt, manifest):
                return None
            return prepare_review_repair(
                journal, attempt, draft=script, draft_ref=script_ref, guard=guard, manifest=manifest
            )

    result, invocation, _ = step.run(
        step.RoleStep(
            stage,
            profile_for(command, stage),
            manifest["prompt_refs"][stage],
            commission.request,
            commission.context,
            commission.parse,
            repair=repair,
            material=author_material.material_handler(
                journal,
                command,
                manifest,
                script_ref=script_ref,
                script=script,
                totals=totals,
                terminal_cut=command.editorial_terminal_cut,
            ),
            failure=lambda error: "independent_reading_output_invalid",
        ),
        journal=journal,
        gateway=gateway,
        generation=generation,
        command=command,
        manifest=manifest,
        totals=totals,
        guard=guard,
    )
    record = result.record
    handoff = None
    if reviewed is not None and manifest.get("reading_audit_contract") is not None:
        from podgen.runtime.editorial.turns import request_payload

        handoff = Revision(reviewed, result, request_payload(journal.request(invocation)))
    return ReadingResult(
        record,
        result.ref,
        result.input_tokens,
        result.output_tokens_or_reservation,
        bool(
            source.base == "revise"
            and record.get("revision", {}).get("application", {}).get("decline_reason")
        ),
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
                outcome.update(
                    revisions_completed=offset(manifest) + index,
                    max_total_revisions=manifest[KEY]["max_total_revisions"],
                    usage_ledger=split_usage(manifest, totals),
                )

            verify_terminal(manifest, index, round_record, outcome, script_record, status)
            return complete(journal, command.run_id, manifest, outcome, round_record)
        journal.record(round_record, record_id=ref.record_id)
        reviewed = ReviewedScript(script_ref, script_record, reports)
        script_record, script_ref, active = rewrite(
            index + 1, script, script_ref, readings, refs, decision, reviewed
        )
        script = script_record["output"]
