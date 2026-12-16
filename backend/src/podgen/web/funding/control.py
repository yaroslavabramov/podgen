"""One installation gate. Replays, settlement and reading existing work never acquire it."""

from uuid import UUID, uuid4

from podgen.domain.errors import Conflict, ContractError
from podgen.persistence.database import json_text, one, query

from ..identity.audit import check_operator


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


def change(tx, *, enabled, expected_revision, operator, reason):
    """A delayed retry to reopen spending cannot override a later shutdown."""
    check_operator(operator, reason)
    row = one(
        tx,
        """UPDATE web_spend_control SET enabled=:enabled,revision=revision+1
           WHERE singleton AND revision=:revision AND enabled<>:enabled
           RETURNING enabled,revision""",
        enabled=enabled,
        revision=expected_revision,
    )
    if not row:
        state = current(tx)
        if state["enabled"] == enabled and state["revision"] in (expected_revision, expected_revision + 1):
            return state
        raise Conflict("spending_control_changed")
    query(
        tx,
        """INSERT INTO web_security_events(event_id, operator_name, event_type, subject_id, details)
           VALUES(:id,:operator,'spending_control',:installation,CAST(:details AS jsonb))""",
        id=uuid4(),
        operator=operator,
        installation=UUID(int=0),
        details=json_text(dict(reason=reason, **row)),
    )
    query(tx, "SELECT pg_notify('podgen_web_jobs','spend_control')")
    return dict(row)
