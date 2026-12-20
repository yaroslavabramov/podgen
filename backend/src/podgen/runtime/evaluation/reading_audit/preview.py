"""Freeze the same audit memory and source script used by ordinary stage execution."""

from dataclasses import replace

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict
from podgen.runtime.editorial.reading_audit.source import prepare
from podgen.runtime.editorial.workflow import base_stage
from podgen.writing.model_policy import EXPANSIONS


def script_after(journal, run_id, manifest, number):
    """Both reviewers and the next writer start from the same completed text."""
    if not number and (initial := manifest["command"].get("initial_script_ref")):
        return initial
    revision = f"revise-{number}" if number else "draft"
    for stage in (EXPANSIONS.get(revision), revision):
        if not stage or stage not in manifest["stages"]:
            continue
        source = journal.invocation(run_id, stage)
        if source and source["status"] == "completed":
            return RuntimeRef(record_kind="tool_execution", record_id=source["output_record_id"]).model_dump(
                mode="json"
            )
    return None


def attach(snapshot, journal, run_id, stage, materials):
    if base_stage(stage) not in ("reader-review", "fact-review"):
        return snapshot
    base = base_stage(stage)
    number = int(stage.rsplit("-", 1)[1]) if stage != base else 0
    ref = script_after(journal, run_id, snapshot.manifest, number)
    if ref is None:
        raise Conflict("preview_audit_native_script_missing")
    script = journal.read(RuntimeRef.model_validate(ref))["output"]
    context = prepare(journal, run_id, stage, snapshot.manifest, materials, script, ref)
    return replace(snapshot, script=script, reading_audit_context=context.view)
