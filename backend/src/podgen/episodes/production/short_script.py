"""A timing exception applies only to the reviewed text at the confirmed revision."""

from podgen.domain.errors import Conflict, ContractError

PENDING = "episode_short_script_confirmation_required"


def check(row, *, accept, revision):
    pending = row["phase"] == "audio" and row["progress"].get("shortfall") is not None
    if pending and not accept:
        raise Conflict(PENDING)
    if accept and (not pending or revision != row["revision"]):
        raise Conflict("episode_short_script_confirmation_unavailable")


def release(row):
    progress = dict(row["progress"])
    progress["accepted_short_script"] = dict(
        revision=row["revision"],
        script_hash=progress.pop("short_script_hash"),
        shortfall=progress.pop("shortfall"),
    )
    progress.pop("error_code", None)
    return progress


def require_release(progress, outcome):
    if gap := outcome.get("shortfall"):
        accepted = progress.get("accepted_short_script", {})
        if accepted.get("script_hash") != outcome["script_hash"] or accepted.get("shortfall") != gap:
            raise ContractError(PENDING)
