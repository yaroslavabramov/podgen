"""One live permission predicate for HTTP, command admission and worker dispatch."""

from dataclasses import dataclass, field
from uuid import UUID

from podgen.domain.errors import AccessDenied, ContractError
from podgen.persistence.database import one, query, read_only
from podgen.persistence.project_access import EVALUATION_ROLES

PAID_OPERATIONS = frozenset({"run", "resume", "continue_budget", "repair", "preview"})


class LoginRequired(ContractError):
    def __init__(self):
        super().__init__("login_required")


@dataclass(frozen=True)
class Grant:
    project_id: UUID
    actor_id: UUID
    account_id: UUID
    role: str
    can_spend: bool
    revision: int
    token_hash: bytes = field(repr=False)

    def require(self, *, write=False, spend=False, manage=False):
        if manage and self.role != "owner":
            raise PermissionError
        if (write or spend) and self.role not in ("owner", "editor"):
            raise PermissionError
        if spend and not self.can_spend:
            raise PermissionError


# Both the owner and the member must remain active. A customer membership
# never grants a role in project_members or identifies an evaluation actor.
_MEMBERS = """
    FROM web_memberships m
    JOIN web_workspaces w USING(project_id)
    JOIN web_accounts a ON a.account_id=m.account_id AND a.suspended_at IS NULL
    JOIN web_accounts o ON o.account_id=w.owner_id AND o.suspended_at IS NULL
    JOIN project_members x ON x.project_id=w.project_id AND x.actor_id=w.actor_id
        AND x.role=ANY(:roles)
"""
_CURRENT = """m.revoked_at IS NULL AND (m.role='owner')=(m.account_id=w.owner_id)"""
_SESSION = """s.token_hash=:token AND s.revoked_at IS NULL AND s.expires_at>clock_timestamp()"""


def list_workspaces(tx, token_hash):
    rows = (
        query(
            tx,
            f"""SELECT s.account_id,g.project_id,g.role,g.can_spend,g.revision
        FROM web_sessions s
        JOIN web_accounts signed_in ON signed_in.account_id=s.account_id AND signed_in.suspended_at IS NULL
        LEFT JOIN LATERAL (
            SELECT m.project_id,m.role,m.can_spend,m.revision {_MEMBERS}
            WHERE m.account_id=s.account_id AND {_CURRENT}
        ) g ON true
        WHERE {_SESSION} ORDER BY (g.role='owner') DESC,g.project_id""",
            token=token_hash,
            roles=list(EVALUATION_ROLES),
        )
        .mappings()
        .all()
    )
    if not rows:
        raise LoginRequired()
    return rows[0]["account_id"], [
        dict(project_id=r["project_id"], role=r["role"], can_spend=r["can_spend"], revision=r["revision"])
        for r in rows
        if r["project_id"] is not None
    ]


def resolve(tx, token_hash, project_id, *, bundle_hash=None):
    """Resolve a single workspace and, only for configuration consumers, its preset pack."""
    presets = ""
    selection = ""
    if bundle_hash is not None:
        selection = ",p.body"
        presets = """LEFT JOIN web_workspace_presets p
            ON p.project_id=m.project_id AND p.bundle_hash=:bundle"""
    row = one(
        tx,
        f"""SELECT s.account_id,g.* FROM web_sessions s
        LEFT JOIN LATERAL (
            SELECT w.actor_id,m.role,m.can_spend,m.revision{selection}
            {_MEMBERS} {presets}
            WHERE {_CURRENT} AND m.account_id=s.account_id AND m.project_id=:project
        ) g ON true WHERE {_SESSION}""",
        token=token_hash,
        project=project_id,
        roles=list(EVALUATION_ROLES),
        bundle=bundle_hash,
    )
    if row is None:
        raise LoginRequired()
    if row["actor_id"] is None:
        raise AccessDenied()
    grant = Grant(
        project_id,
        row["actor_id"],
        row["account_id"],
        row["role"],
        row["can_spend"],
        row["revision"],
        token_hash,
    )
    return grant, row.get("body")


def _executor_fields(episode_id):
    # Playback binds one published revision to exactly the actor and project
    # proven in this snapshot. General workspace reads need no episode lookup.
    fields = "x.role AS executor_role"
    if episode_id is not None:
        fields += """,(SELECT r.revision FROM episode_production_runs r
            WHERE r.project_id=x.project_id AND r.actor_id=x.actor_id
            AND r.run_id=:episode) AS episode_revision"""
    return fields


def authorize(tx, grant, *, write=False, spend=False, manage=False, episode_id=None):
    """Recheck the bound session and grant. A newer grant requires a new request."""
    locked = " FOR SHARE OF a,o,m,x,s" if (write or spend or manage) and not read_only(tx) else ""
    row = one(
        tx,
        f"""SELECT m.role,m.can_spend,{_executor_fields(episode_id)} {_MEMBERS}
        JOIN web_sessions s ON s.account_id=m.account_id
        WHERE {_SESSION} AND {_CURRENT} AND m.project_id=:p AND m.account_id=:account
        AND m.revision=:revision AND w.actor_id=:actor{locked}""",
        token=grant.token_hash,
        episode=episode_id,
        p=grant.project_id,
        account=grant.account_id,
        revision=grant.revision,
        actor=grant.actor_id,
        roles=list(EVALUATION_ROLES),
    )
    if row is None or (row["role"], row["can_spend"]) != (grant.role, grant.can_spend):
        raise AccessDenied()
    grant.require(write=write, spend=spend, manage=manage)
    return row


def _local(episode_id, lock):
    return f"""SELECT {_executor_fields(episode_id)} FROM project_members x
        WHERE x.project_id=:p AND x.actor_id=:actor AND x.role=ANY(:roles)
        AND NOT EXISTS (SELECT FROM web_workspaces w WHERE w.project_id=x.project_id)""" + (
        " FOR SHARE OF x" if lock else ""
    )


def local_executor(tx, project_id, actor_id, *, lock=False, episode_id=None):
    """A local installation can never point at a hosted tenant, even with its actor ID."""
    return one(
        tx,
        _local(episode_id, lock),
        p=project_id,
        episode=episode_id,
        actor=actor_id,
        roles=list(EVALUATION_ROLES),
    )


def job_grant(project_id, actor_id, initiator_id, operation, *, grant_revision, lock):
    """The original grant must still exist, even after the browser session expires."""
    if operation != "accept" and operation not in PAID_OPERATIONS:
        raise PermissionError
    params = dict(p=project_id, actor=actor_id, roles=list(EVALUATION_ROLES))
    if initiator_id is None:
        if grant_revision is not None:
            raise PermissionError
        return _local(None, lock), params
    return (
        f"""SELECT x.role AS executor_role {_MEMBERS}
        WHERE {_CURRENT} AND m.project_id=:p AND w.actor_id=:actor
        AND m.account_id=:account AND m.revision=:grant_revision
        AND m.role IN ('owner','editor') AND (m.can_spend OR :free)"""
        + (" FOR SHARE OF a,o,m,x" if lock else ""),
        dict(params, account=initiator_id, grant_revision=grant_revision, free=operation == "accept"),
    )


def authorize_job(tx, project_id, actor_id, initiator_id, operation, *, grant_revision, lock=False):
    sql, params = job_grant(
        project_id, actor_id, initiator_id, operation, grant_revision=grant_revision, lock=lock
    )
    if not one(tx, sql, **params):
        raise PermissionError
