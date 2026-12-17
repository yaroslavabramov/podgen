"""Separate immutable trace metadata from potentially large wire payloads."""

from uuid import UUID

from podgen.domain.errors import ContractError


def archive_value(value):
    """Detach a JSON-shaped value using the same representation as private/3 storage."""
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, dict):
        return {key: archive_value(child) for key, child in value.items()}
    if isinstance(value, (tuple, list)):
        return [archive_value(child) for child in value]
    return value


def entry_row(project, step):
    full_views = archive_value(step.views)
    views = [{key: value for key, value in view.items() if key != "payload"} for view in full_views]
    for view, full in zip(views, full_views, strict=True):
        payload = full["payload"]
        if "event_kind" in payload:
            view["event"] = dict(
                kind=payload["event_kind"], source_turn_index=payload["data"].get("source_turn_index")
            )
    aliases = [UUID(view["record_id"]) for view in views]
    if len(aliases) != len(set(aliases)):
        raise ContractError("private_duplicate_archive_reference")
    return dict(
        project_id=project,
        run_id=step.run_id,
        entry_id=step.entry_id,
        checkpoint_kind=step.kind,
        operation_id=step.operation_id,
        attempt_id=step.attempt_id,
        step_id=step.step_id,
        step_index=step.step_index,
        input_set_id=step.input_set_id,
        archive_views=views,
        archive_payloads=[view["payload"] for view in full_views],
        archive_ids=aliases,
        owned_objects={slot: obj.reference.model_dump(mode="json") for slot, obj in step.objects.items()},
        owned_hashes=sorted({obj.reference.sha256 for obj in step.objects.values()}),
        parent_entries=list(step.parents),
    )
