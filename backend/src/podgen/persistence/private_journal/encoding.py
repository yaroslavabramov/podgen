"""Encode writing records and their private file bindings."""

from uuid import UUID

from sqlalchemy import Integer, Text, column, table
from sqlalchemy.dialects.postgresql import ARRAY, JSON
from sqlalchemy.dialects.postgresql import UUID as SQLUUID

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.references import walk_values


def archive_value(value):
    """Detach a JSON-shaped value."""
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, dict):
        return {key: archive_value(child) for key, child in value.items()}
    if isinstance(value, (tuple, list)):
        return [archive_value(child) for child in value]
    return value


def entry_row(project, step):
    return dict(
        project_id=project,
        run_id=step.run_id,
        entry_id=step.entry_id,
        checkpoint_kind=step.kind,
        operation_id=step.operation_id,
        attempt_id=step.attempt_id,
        step_id=step.step_id,
        step_index=step.step_index,
        last_input_id=step.last_input_id,
    )


records_table = table(
    "writing_records",
    column("project_id", SQLUUID),
    column("entry_id", SQLUUID),
    column("position", Integer),
    column("record_id", SQLUUID),
    column("record_kind", Text),
    column("event_kind", Text),
    column("source_turn_index", Integer),
    column("payload", JSON),
    column("file_keys", ARRAY(Text)),
)


def record_rows(project, step):
    """Bind each record only to the private files its payload actually uses."""
    files = {obj.reference for obj in step.objects}
    local = {RuntimeRef(record_id=v["record_id"], record_kind=v["record_kind"]) for v in step.views}
    rows, external = [], set()
    for position, view in enumerate(step.views):
        payload = archive_value(view["payload"])
        refs = {ref for _, _, ref in walk_values(payload)}
        external.update(refs - files - local)
        rows.append(
            dict(
                project_id=project,
                entry_id=step.entry_id,
                position=position,
                record_id=UUID(view["record_id"]),
                record_kind=view["record_kind"],
                event_kind=payload.get("event_kind"),
                source_turn_index=payload["data"].get("source_turn_index")
                if "event_kind" in payload
                else None,
                payload=payload,
                file_keys=sorted(ref.storage_key for ref in refs & files),
            )
        )
    return rows, external
