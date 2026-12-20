"""Paid previews: the cast preview and a single voice sample."""

from podgen.domain.errors import Conflict, ContractError

from .preview import VERSION


def execute(store, job, *, paid, audio_transport=None):
    if not paid:
        raise ContractError("paid_previews_disabled")
    row = job
    if row["status"] != "running" or row["delivery_id"] is None:
        raise Conflict("audition_not_claimed")
    if row["prepared"].get("version") == VERSION:
        from .preview import execute as preview_execute

        return preview_execute(store, row, audio_transport)
    if row.get("initiator_id") is not None:
        raise ContractError("unsupported_paid_preview")
    if row["prepared"].get("kind") == "voice":
        from .voice import execute as execute_voice

        return execute_voice(store, row, audio_transport)
    raise ContractError("audition_preview_version_changed")
