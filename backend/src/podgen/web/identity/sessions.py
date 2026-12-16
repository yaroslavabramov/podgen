"""Server-side credentials. Only a digest of each random browser secret reaches PostgreSQL."""

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from uuid import uuid4

from podgen.persistence.database import one, query

from .access import LoginRequired, list_workspaces
from .audit import record_operator

SESSION_SECONDS = 12 * 60 * 60
ATTEMPT_SECONDS = 10 * 60
_SECRET = re.compile(r"[A-Za-z0-9_-]{43}")


@dataclass(frozen=True)
class Identity:
    issuer: str
    subject: str


def new_secret() -> str:
    return secrets.token_urlsafe(32)


def fingerprint(secret: str | None) -> bytes:
    if not secret or not _SECRET.fullmatch(secret):
        raise LoginRequired()
    return hashlib.sha256(secret.encode("ascii")).digest()


def csrf_token(secret: str) -> str:
    fingerprint(secret)
    return hmac.digest(secret.encode("ascii"), b"podgen/csrf/1", "sha256").hex()


def start_attempt(database, state, browser, provider_hash):
    with database.transaction() as tx:
        query(
            tx,
            """INSERT INTO web_login_attempts(state_hash,browser_hash,provider_hash,expires_at)
            VALUES (:state,:browser,:provider,now()+make_interval(secs=>:ttl))""",
            state=fingerprint(state),
            browser=fingerprint(browser),
            provider=provider_hash,
            ttl=ATTEMPT_SECONDS,
        )


def consume_attempt(database, state, browser, provider_hash):
    """Consume before the code exchange. An interrupted exchange needs a fresh login."""
    with database.transaction() as tx:
        if not one(
            tx,
            """DELETE FROM web_login_attempts WHERE state_hash=:state AND browser_hash=:browser
            AND provider_hash=:provider AND expires_at>clock_timestamp() RETURNING 1""",
            state=fingerprint(state),
            browser=fingerprint(browser),
            provider=provider_hash,
        ):
            raise LoginRequired()


def sign_in(database, identity, provision, *, previous=None):
    """Create the account, personal workspace, eligible profiles and first session atomically."""
    secret = new_secret()
    with database.transaction() as tx:
        account = one(
            tx,
            """INSERT INTO web_accounts(account_id,issuer,subject) VALUES(:id,:issuer,:subject)
            ON CONFLICT (issuer,subject) DO NOTHING RETURNING account_id""",
            id=uuid4(),
            issuer=identity.issuer,
            subject=identity.subject,
        )
        if account is None:
            account = one(
                tx,
                """SELECT account_id FROM web_accounts
                WHERE issuer=:issuer AND subject=:subject AND suspended_at IS NULL FOR SHARE""",
                issuer=identity.issuer,
                subject=identity.subject,
            )
            if not account:
                raise LoginRequired()
        else:
            _personal_workspace(tx, account["account_id"], provision)

        if previous and _SECRET.fullmatch(previous):
            query(
                tx,
                "UPDATE web_sessions SET revoked_at=now() WHERE token_hash=:token AND revoked_at IS NULL",
                token=fingerprint(previous),
            )
        query(
            tx,
            """INSERT INTO web_sessions(token_hash,account_id,expires_at)
            VALUES(:token,:account,clock_timestamp()+make_interval(secs=>:ttl))""",
            token=fingerprint(secret),
            account=account["account_id"],
            ttl=SESSION_SECONDS,
        )
    return secret


def _personal_workspace(tx, account_id, provision):
    project, actor = uuid4(), uuid4()
    query(
        tx,
        """WITH project AS (
            INSERT INTO projects(project_id,namespace_kind) VALUES(:project,'tenant')
            RETURNING project_id
        ), executor AS (
            INSERT INTO project_members(project_id,actor_id,role)
            SELECT project_id,:actor,'evaluator' FROM project RETURNING project_id,actor_id
        ), workspace AS (
            INSERT INTO web_workspaces(project_id,actor_id,owner_id)
            SELECT project_id,actor_id,:account FROM executor RETURNING project_id,owner_id
        )
        INSERT INTO web_memberships(project_id,account_id,role,can_spend)
        SELECT project_id,owner_id,'owner',true FROM workspace""",
        project=project,
        actor=actor,
        account=account_id,
    )
    provision(tx, project, actor)


def describe(database, secret):
    token = fingerprint(secret)
    with database.read_transaction() as tx:
        account_id, workspaces = list_workspaces(tx, token)
    return dict(account_id=account_id, csrf_token=csrf_token(secret), workspaces=workspaces)


def logout(database, secret, *, everywhere=False):
    token = fingerprint(secret)
    with database.transaction() as tx:
        if everywhere:
            query(
                tx,
                """UPDATE web_sessions SET revoked_at=now()
                WHERE revoked_at IS NULL AND account_id=(
                    SELECT account_id FROM web_sessions WHERE token_hash=:token
                      AND revoked_at IS NULL AND expires_at>clock_timestamp()
                )""",
                token=token,
            )
        else:
            query(
                tx,
                "UPDATE web_sessions SET revoked_at=now() WHERE token_hash=:token AND revoked_at IS NULL",
                token=token,
            )


def invalidate_restored(tx, *, operator, reason, revision):
    """A restored snapshot may contain credentials revoked after the backup."""
    counts = dict(
        attempts=query(tx, "DELETE FROM web_login_attempts").rowcount,
        sessions=query(tx, "DELETE FROM web_sessions").rowcount,
    )
    record_operator(
        tx, "restore_logins_invalidated", operator=operator, reason=reason, revision=revision, **counts
    )
    return counts


def purge_expired(database, *, limit=1000):
    """Bound periodic cleanup independently from login, status and media traffic."""
    with database.transaction() as tx:
        return sum(
            query(
                tx,
                f"""DELETE FROM {table} WHERE {key} IN (
                    SELECT {key} FROM {table} WHERE expires_at<=now()
                    ORDER BY expires_at LIMIT :n FOR UPDATE SKIP LOCKED
                )""",
                n=limit,
            ).rowcount
            for table, key in (("web_login_attempts", "state_hash"), ("web_sessions", "token_hash"))
        )
