"""Parse, check and bind a reading or rewrite to its commissioned script."""

from pydantic import ValidationError

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict, ContractError
from podgen.runtime.evaluation import source_tool_contract
from podgen.writing.revision import verification
from podgen.writing.roles import WriteOutput

from .contracts import RunFailure
from .reading_commission import Commission
from .review_repair import apply_anchor_repair
from .scripts import script_view
from .validation import load_unique_json


def _parse(journal, invocation, raw, manifest, materials, commission):
    model, references = commission.model, commission.references
    script, base, audit = commission.source.script, commission.source.base, commission.audit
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
    if audit is None and base == "fact-review" and source_tool_contract.from_manifest(manifest) is not None:
        from podgen.writing.source_tools import resolve_review_reads

        from .source_tool_trace import successful_read_passages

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
    recheck, audit = commission.recheck, commission.audit
    audit_report = None
    parsed.validate_against(WriteOutput.model_validate(script))
    if recheck is not None:
        parsed.verify_assignments(recheck)
    expected = (
        "script_only"
        if base == "reader-review" and recheck is None and (audit is None or audit.view["phase"] == "first")
        else "informed"
    )
    if parsed.reading_mode != expected:
        raise ValueError("reading_access_mode_mismatch")
    if base == "fact-review" and any(
        set(finding.support_labels) - set(materials.material_catalog) for finding in parsed.findings
    ):
        raise ValueError("fact_finding_unknown_support_label")
    if parsed.recommendation == "needs_material" and not parsed.research_requests:
        raise ValueError("needs_material_requires_anchored_question")
    if audit is not None:
        from .reading_audit.lifecycle import finalize

        normalized, audit_report = finalize(journal, invocation, parsed, audit, materials, script)
        from podgen.writing.reading_audit.registry import model as admitted_model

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
    if commission.recheck is not None:
        from . import recheck_source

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
                version=manifest[verification.KEY],
            )
        except (ValidationError, ValueError, ContractError):
            raise RunFailure(
                "independent_reading_output_invalid",
                run_id=command.run_id,
                invocation_id=invocation["invocation_id"],
            ) from None

    if recovered and commission.revision:
        commission.revision.verify(record)
    return issued
