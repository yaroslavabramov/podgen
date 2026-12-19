"""Native recording, independent readings and native audio; never a second generator."""

from podgen.domain.errors import Conflict, ContractError

from .preview_native import SUPPORTED


def execute(store, job, *, paid, model_provider=None, audio_transport=None):
    if not paid:
        raise ContractError("paid_previews_disabled")
    row = job
    if row["status"] != "running" or row["delivery_id"] is None:
        raise Conflict("audition_not_claimed")
    if row["prepared"].get("version") in SUPPORTED:
        from .preview_execution import execute as preview_execute

        return preview_execute(store, row, model_provider, audio_transport)
    if row.get("initiator_id") is not None:
        raise ContractError("unsupported_paid_preview")
    if row["prepared"].get("kind") == "voice":
        from .voice import execute as execute_voice

        return execute_voice(store, row, audio_transport)
    raise ContractError("audition_preview_version_changed")
