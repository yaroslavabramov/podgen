"""An owner may grant an existing account access without changing its internal project role."""

from typing import Literal
from uuid import UUID, uuid4

from pydantic import Field, model_validator

from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.persistence.database import json_text, one, query

from ..input_types import Input
from .audit import record


class MemberChange(Input):
    expected_revision: int = Field(ge=0, lt=2**63, strict=True)
    role: Literal["editor", "viewer"] | None
    can_spend: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def editor_spending(self):
        if self.role != "editor" and self.can_spend:
            raise ValueError("Only an editor can receive spending permission.")
        return self


class Member(Input):
    account_id: UUID
    role: Literal["owner", "editor", "viewer"] | None
    can_spend: bool
    revision: int


def _member(row):
    return Member(
        account_id=row["account_id"],
        role=row["role"] if row["revoked_at"] is None else None,
        can_spend=row["can_spend"] and row["revoked_at"] is None,
        revision=row["revision"],
    )


def members(store, *, after=None):
    with store.repo.database.read_transaction() as tx:
        store.authorize(tx, manage=True)
        rows = (
            query(
                tx,
                """SELECT account_id,role,can_spend,revision,revoked_at FROM web_memberships
            WHERE project_id=:p"""
                + (" AND account_id>:cursor" if after else "")
                + " ORDER BY account_id LIMIT 101",
                p=store.project,
                cursor=after,
            )
            .mappings()
            .all()
        )
    return dict(
        items=[_member(r) for r in rows[:100]],
        next_cursor=rows[99]["account_id"] if len(rows) > 100 else None,
    )


def change(store, account_id, body):
    with store.repo.database.transaction() as tx:
        store.authorize(tx, manage=True)
        if account_id == store.initiator_id:
            raise PermissionError
        # Serializes changes affecting the same user, including simultaneous invitations
        # to different workspaces. An account can belong to at most 100 active workspaces.
        if not one(tx, "SELECT 1 FROM web_workspaces WHERE owner_id=:a FOR NO KEY UPDATE", a=account_id):
            raise AccessDenied()
        row = one(
            tx,
            """SELECT account_id,role,can_spend,revision,revoked_at FROM web_memberships
            WHERE project_id=:p AND account_id=:account FOR UPDATE""",
            p=store.project,
            account=account_id,
        )
        current = _member(row) if row else None
        if (
            current
            and (current.role, current.can_spend) == (body.role, body.can_spend)
            and current.revision in (body.expected_revision, body.expected_revision + 1)
        ):
            return current
        if body.expected_revision != (current.revision if current else 0):
            raise Conflict("membership_changed")
        if body.role is None and not current:
            raise AccessDenied()
        if body.role and (not current or current.role is None):
            if one(
                tx,
                """SELECT 1 FROM web_memberships
                   WHERE account_id=:a AND revoked_at IS NULL OFFSET 99 LIMIT 1""",
                a=account_id,
            ):
                raise Conflict("account_workspace_limit")
        changed = one(
            tx,
            """INSERT INTO web_memberships(project_id,account_id,role,can_spend)
               VALUES (:p,:a,:role,:spend)
               ON CONFLICT (project_id,account_id) DO UPDATE
               SET role=excluded.role,can_spend=excluded.can_spend,revision=web_memberships.revision+1,
                   revoked_at=CASE WHEN :revoke THEN now() ELSE NULL END
               RETURNING account_id,role,can_spend,revision,revoked_at""",
            p=store.project,
            a=account_id,
            role=body.role or current.role,
            spend=body.can_spend,
            revoke=body.role is None,
        )
        record(
            tx,
            store,
            "membership",
            account_id,
            revision=changed["revision"],
            role=body.role,
            can_spend=body.can_spend,
        )
        return _member(changed)


def suspend(database, account_id, *, suspended: bool, operator: str, reason: str):
    """Only a trusted administrative process may suspend or reinstate an account."""
    if not operator.strip() or not reason.strip() or len(operator) > 128 or len(reason) > 1000:
        raise ContractError("operator_and_reason_required")
    with database.transaction() as tx:
        previous = one(
            tx, "SELECT suspended_at FROM web_accounts WHERE account_id=:a FOR UPDATE", a=account_id
        )
        if previous is None:
            raise AccessDenied()
        if (previous["suspended_at"] is not None) == suspended:
            return False
        query(
            tx,
            """UPDATE web_accounts SET suspended_at=CASE WHEN :s THEN now() ELSE NULL END
            WHERE account_id=:a""",
            a=account_id,
            s=suspended,
        )
        if suspended:
            query(
                tx,
                "UPDATE web_sessions SET revoked_at=now() WHERE account_id=:a AND revoked_at IS NULL",
                a=account_id,
            )
            # Invalidate every unexecuted grant, including colleagues acting for this owner.
            # Reinstatement can never revive an old paid instruction.
            query(
                tx,
                """WITH affected AS (
                  SELECT m.project_id,m.account_id FROM web_memberships m WHERE m.revoked_at IS NULL AND
                  (m.account_id=:a OR m.project_id=(SELECT project_id FROM web_workspaces WHERE owner_id=:a))
                  ORDER BY m.project_id,m.account_id FOR UPDATE
                )
                UPDATE web_memberships m SET revision=revision+1 FROM affected
                WHERE (m.project_id,m.account_id)=(affected.project_id,affected.account_id)""",
                a=account_id,
            )
        query(
            tx,
            """INSERT INTO web_security_events(event_id,operator_name,event_type,subject_id,details)
              VALUES(:id,:operator,:event,:subject,CAST(:details AS jsonb))""",
            id=uuid4(),
            operator=operator,
            event="suspend" if suspended else "reinstate",
            subject=account_id,
            details=json_text(dict(reason=reason)),
        )
        return True
