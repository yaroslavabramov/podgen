"""Two independent readings per script version and bounded rewrites."""

from dataclasses import dataclass
from functools import cached_property

import podgen.runtime.editorial.drafting as author_material
from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict
from podgen.runtime.editorial.attempts import REVIEW_REPAIRS
from podgen.runtime.editorial.contracts import run_manifest_ref
from podgen.runtime.editorial.drafting import (
    ReviewedScript,
    Revision,
    StageResult,
    script_view,
)
from podgen.runtime.editorial.invocation.edits import changes
from podgen.runtime.editorial.reading_audit.lifecycle import finalize
from podgen.runtime.editorial.reading_audit.source import prepare as prepare_audit
from podgen.runtime.editorial.repairs import apply_review_repair, eligible, prepare_review_repair
from podgen.runtime.editorial.revision import prepare as prepare_revision
from podgen.runtime.editorial.workflow import (
    VERSION,
    base_stage,
    load_unique_json,
    output_model,
    profile_for,
)
from podgen.runtime.models import reader_transport
from podgen.runtime.models.provider_contracts import tool_policy
from podgen.runtime.requests import expansion, source_tool_contract
from podgen.runtime.requests.role_request import compile_reading_request
from podgen.writing import prompt_cache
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
        return audit

    @cached_property
    def revision_source(self):
        source = self.source
        if source.active:
            if source.active.result.ref.model_dump(mode="json") != source.script_ref:
                raise Conflict("revision_expansion_source_mismatch")
            return source.active.result.record
        if source.reviewed:
            if source.reviewed.ref != source.script_ref:
                raise Conflict("revision_source_mismatch")
            return source.reviewed.script
        return self.journal.read(RuntimeRef.model_validate(source.script_ref))

    @cached_property
    def revision(self):
        source, materials = self.source, self.materials
        if source.base != "revise":
            return None
        return prepare_revision(
            self.journal,
            source.stage,
            self.manifest,
            script=source.script,
            source=self.revision_source,
            readings=source.readings,
            reading_refs=source.reading_refs,
            speakers=materials.speaker_labels,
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
            reference_catalog=self.references,
            prompt_cache_layout=prompt_cache.from_manifest(manifest),
            source_tool_contract=contract,
            source_instruction_variant=source_variant_for_request(manifest, source.stage),
            messages_tool_policy=tool_policy(manifest, source.stage),
            reader_response_transport=reader_transport.for_stage(manifest, source.stage),
            revision_context_contract=revision_context_from_manifest(manifest),
            reading_audit_context=self.audit.view if self.audit is not None else None,
            revision_tools=manifest.get("revision_tools"),
            expansion_instructions=manifest.get(expansion.KEY),
            **revision.inputs if revision else {},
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
            receipts = changes(self.journal, invocation) if revision.selection["mode"] == "structural" else ()
            output, composition, revised = revision.apply(wire_output, receipts=receipts)
        else:
            if source.base in ("reader-review", "fact-review"):
                parsed, audit_report = self._review(invocation, parsed)
            elif {row.speaker for row in parsed.utterances} != set(self.materials.speaker_labels):
                raise ValueError("speaker_labels_mismatch")
            output = parsed.model_dump(mode="json")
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
            spoken_view=script_view(invocation["invocation_id"], output, self.revision_source)
            if revision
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
            if expansion.KEY in self.manifest and (history := revision.history_after(source.readings)):
                record["edit_history"] = history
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
    active=None,
    reviewed=None,
):
    from podgen.runtime.editorial import step

    source = ReadingInput(
        stage, script, script_ref, readings, reading_refs, decision, approved_plan, active, reviewed
    )
    commission = Commission(journal, command, manifest, materials, source)
    repair = None
    if source.base in ("reader-review", "fact-review"):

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
    if source.base == "revise" and active is not None:
        handoff = Revision(active.source, result, active.writer)
    elif reviewed is not None:
        handoff = Revision(reviewed, result, author_material.revision_assignment(journal, invocation))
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
