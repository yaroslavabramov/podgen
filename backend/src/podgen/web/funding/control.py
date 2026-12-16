"""One installation gate. Replays, settlement and reading existing work never acquire it."""

from podgen.domain.errors import Conflict, ContractError
from podgen.persistence.database import one, query

from ..identity.audit import check_operator, record_operator


def current(tx, *, lock=False):
    row = one(
        tx,
        "SELECT enabled,revision FROM web_spend_control WHERE singleton" + (" FOR SHARE" if lock else ""),
    )
    if not row:
        raise ContractError("spending_control_unavailable")
    return dict(row)


def require_enabled(tx, *, lock):
    if not current(tx, lock=lock)["enabled"]:
        raise Conflict("new_spending_paused")


def change(tx, *, enabled, expected_revision, operator, reason, renew_pause=False):
    """A delayed retry to reopen spending cannot override a later shutdown."""
    check_operator(operator, reason)
    if renew_pause and enabled:
        raise ContractError("cannot_renew_enabled_spending")
    row = one(
        tx,
        """UPDATE web_spend_control SET enabled=:enabled,revision=revision+1
           WHERE singleton AND revision=:revision AND (enabled<>:enabled OR :renew)
           RETURNING enabled,revision""",
        enabled=enabled,
        revision=expected_revision,
        renew=renew_pause,
    )
    if not row and renew_pause:
        raise Conflict("spending_control_changed")
    if not row:
        state = current(tx)
        if state["enabled"] == enabled and state["revision"] in (expected_revision, expected_revision + 1):
            return state
        raise Conflict("spending_control_changed")
    record_operator(tx, "spending_control", operator=operator, reason=reason, **row)
    query(tx, "SELECT pg_notify('podgen_web_jobs','spend_control')")
    return dict(row)
