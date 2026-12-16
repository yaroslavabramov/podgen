"""Map Procrastinate deliveries to authorized, leased application operations."""

import hashlib
from contextlib import contextmanager
from dataclasses import dataclass
from uuid import uuid4

from podgen.persistence.database import one, query


@contextmanager
def transaction(database, lease_seconds):
    """A busy grant must yield the slot before other projects miss their deadlines."""
    lease_ms = lease_seconds * 1000
    with database.transaction() as tx:
        query(
            tx,
            """SELECT set_config('lock_timeout',:lock_wait,true),
                      set_config('statement_timeout',:statement_wait,true)""",
            lock_wait=f"{max(1, min(200, int(lease_ms / 100)))}ms",
            statement_wait=f"{max(1, min(5000, int(lease_ms / 10)))}ms",
        )
        yield tx


@dataclass(frozen=True)
class Lane:
    table: str
    key: str
    kind: str
    predicate: str = "TRUE"

    def job(self, row):
        value = dict(row, kind=self.kind)
        if self == AUDITIONS:
            value["operation"] = "preview"
        return value


_SHORT = "(operation='accept' OR (resume_revision IS NOT NULL AND NOT research_ready))"
CONTROL = Lane("web_commands", "command_id", "control", _SHORT)
COMMANDS = Lane("web_commands", "command_id", "command", "NOT " + _SHORT)
AUDITIONS = Lane("web_auditions", "audition_id", "audition")


def lane_for(job):
    return AUDITIONS if "audition_id" in job else COMMANDS


def queues(local, lane, paid):
    # Match web_deliver. Short queue names also fit Procrastinate LISTEN channels.
    prefix = "pod_"
    if local:
        scope = f"{local[0]}:{local[1]}".encode()
        prefix += hashlib.md5(scope, usedforsecurity=False).hexdigest()[:24] + "_"
    if lane == CONTROL:
        return [prefix + "accept", *([prefix + "poll"] if paid else [])]
    return [prefix + ("preview" if lane == AUDITIONS else "episode")]


def _scope(local):
    if local is None:
        return (
            """EXISTS (SELECT FROM web_workspaces w
            WHERE w.project_id=q.project_id AND w.actor_id=q.actor_id)""",
            {},
        )
    return (
        """q.project_id=:project AND q.actor_id=:actor
        AND NOT EXISTS (SELECT FROM web_workspaces w WHERE w.project_id=q.project_id)""",
        dict(project=local[0], actor=local[1]),
    )


def expired(tx, lane, local):
    scope, params = _scope(local)
    rows = query(
        tx,
        f"""SELECT * FROM {lane.table} q WHERE q.status='running' AND {scope}
            AND q.lease_until<=statement_timestamp() ORDER BY q.lease_until
            LIMIT 8 FOR UPDATE OF q SKIP LOCKED""",
        **params,
    )
    return [lane.job(row) for row in rows.mappings()]


class Paused(Exception):
    """Keep an unstarted delivery pending while provider work is disabled."""


def activate(tx, lane, local, delivery_id, ttl):
    scope, params = _scope(local)
    row = one(
        tx,
        f"""
        UPDATE {lane.table} q SET status='running',claim_token=:token,claimed_at=clock_timestamp(),
            lease_until=clock_timestamp()+:ttl*interval '1 second'
            {",updated_at=now()" if lane == AUDITIONS else ""}
        WHERE q.delivery_id=:delivery AND q.status='queued' AND {lane.predicate} AND {scope}
        RETURNING q.*""",
        token=uuid4(),
        ttl=ttl,
        delivery=delivery_id,
        **params,
    )
    if not row:
        return None  # Cancelled, superseded or already started.
    if (
        local is None
        and lane != CONTROL
        and not one(tx, "SELECT 1 FROM web_spend_control WHERE singleton AND enabled FOR SHARE")
    ):
        raise Paused()
    return lane.job(row)
