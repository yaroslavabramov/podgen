"""The reviewed version and its successor are the only history needed by a live round."""

from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import UUID

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict
from podgen.writing.projections import indexed_draft

from .reading_workflow import base_stage
from .request_payload import request_payload

if TYPE_CHECKING:
    from .stage import StageResult


@dataclass(frozen=True)
class ReviewedScript:
    ref: dict
    script: dict
    reports: dict[str, "StageResult"]

    def records(self, script_ref, reading_refs):
        if self.ref != script_ref or self.reports.keys() != reading_refs.keys():
            raise Conflict("revision_readings_binding_mismatch")
        for origin, result in self.reports.items():
            if result.ref.model_dump(mode="json") != reading_refs[origin]:
                raise Conflict("revision_readings_binding_mismatch")
        return self.script, [self.reports[role].record for role in reading_refs]


@dataclass(frozen=True)
class Revision:
    """One completed rewrite and its original assignment, independent of the archive."""

    source: ReviewedScript
    result: "StageResult"
    writer: dict


@dataclass(frozen=True)
class PreviousReading:
    revision: dict
    before: dict
    writer: dict
    prior: dict
    prior_ref: RuntimeRef
    manifest: dict


def previous_reading(journal, run_id, stage, script, script_ref, manifest, active):
    """Use the committed pair in the live cycle. Rebuild it on replay or cross-run continuation."""
    role = "fact" if base_stage(stage) == "fact-review" else "reader"
    rewrite_stage = "revise-" + stage.rsplit("-", 1)[1]
    if active is None:
        from .source_tool_trace import commission_invocation

        revision = journal.invocation(run_id, rewrite_stage)
        if revision is None or revision["status"] != "completed":
            raise Conflict("audit_native_revision_missing")
        record = journal.output(revision)
        current = RuntimeRef(record_kind="tool_execution", record_id=revision["output_record_id"])
        prior_ref = RuntimeRef.model_validate(record["reading_refs"][role])
        previous, prior = journal.read_many([RuntimeRef.model_validate(record["script_ref"]), prior_ref])
        writer = request_payload(journal.request(commission_invocation(journal, revision)))
        prior_run = UUID(prior["run_id"])
        prior_manifest = manifest if prior_run == run_id else journal.manifest(prior_run)
        attempt = journal.invocation(prior_run, prior["stage"])
        if (
            attempt is None
            or attempt["status"] != "completed"
            or attempt["output_record_id"] != prior_ref.record_id
        ):
            raise Conflict("audit_previous_report_missing_or_mismatched")
    else:
        current, record = active.result.ref, active.result.record
        previous, writer, prior_manifest = active.source.script, active.writer, manifest
        report = active.source.reports[role]
        prior, prior_ref = report.record, report.ref
        if record["script_ref"] != active.source.ref or prior["run_id"] != str(run_id):
            raise Conflict("audit_previous_report_missing_or_mismatched")
    before = previous["output"]
    if (
        record["stage"] != rewrite_stage
        or record["run_id"] != str(run_id)
        or current.model_dump(mode="json") != script_ref
        or record["output"] != script
        or record["script_hash"] != digest(before)
        or writer["script"] != indexed_draft(before)
    ):
        raise Conflict("audit_revision_binding_mismatch")
    if (
        prior_ref.model_dump(mode="json") != record["reading_refs"][role]
        or base_stage(prior["stage"]) != base_stage(stage)
        or prior["script_ref"] != record["script_ref"]
        or prior["script_hash"] != digest(before)
    ):
        raise Conflict("audit_previous_report_missing_or_mismatched")
    return PreviousReading(record, before, writer, prior, prior_ref, prior_manifest)
