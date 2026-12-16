"""Shared production recheck test inputs and helpers."""

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef


def complete(journal, row, value):
    ref = journal.save(
        dict(
            {"reading_refs": journal.records[row["request_record_id"]]["context"].get("reading_refs")},
            **value,
            invocation_id=str(row["invocation_id"]),
            request_ref=dict(record_kind="tool_execution", record_id=str(row["request_record_id"])),
        )
    )
    row.update(status="completed", output_record_id=RuntimeRef.model_validate(ref).record_id)
    return ref


def previous_review(journal, run_id, stage, script, script_ref, review):
    row = journal.prepare(run_id, stage, {}, dict(script_ref=script_ref, script_hash=digest(script)))
    return complete(
        journal,
        row,
        dict(
            output=review, stage=stage, run_id=str(run_id), script_ref=script_ref, script_hash=digest(script)
        ),
    )
