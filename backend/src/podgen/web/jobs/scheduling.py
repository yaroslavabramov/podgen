"""Choose one due row per project without scanning completed history."""

from contextlib import contextmanager
from dataclasses import dataclass
from uuid import uuid4

from podgen.persistence.database import one, query


@contextmanager
def transaction(database, lease_seconds):
    """Only the scheduler shares a thread with lease renewal. Keep its waits short."""
    # A scan can encounter several busy tenants. Budget 1% of the lease for a
    # lock wait, 10% for a statement, capped at 200 ms and 5 s respectively.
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


def _pending(lane, scope, paid, *, hosted):
    if lane == CONTROL:
        enabled = "TRUE" if paid else "q.operation='accept'"
    elif not paid:
        enabled = "FALSE"
    elif hosted:
        enabled = "EXISTS (SELECT FROM web_spend_control WHERE singleton AND enabled)"
    else:
        enabled = "TRUE"
    return f"""q.status='queued' AND {lane.predicate} AND {enabled} AND {scope}
        AND NOT EXISTS (SELECT FROM {lane.table} a
            WHERE a.project_id=q.project_id AND a.status='running')"""


def _due(lane, pending):
    # A blocked project cannot donate its turn to its own second job. Use
    # exactly this order both to advertise a lane and to make a durable claim.
    table, key = lane.table, lane.key
    return f"""WITH eligible AS (
            SELECT DISTINCT ON (q.project_id) q.project_id,q.{key},q.available_at,q.created_at
            FROM {table} q WHERE {pending} AND q.available_at<=statement_timestamp()
            ORDER BY q.project_id,q.available_at,q.created_at,q.{key}
        )
            SELECT j.project_id,j.{key} FROM eligible e JOIN {table} j USING(project_id,{key})
            LEFT JOIN LATERAL (
                SELECT claimed_at FROM {table}
                WHERE project_id=e.project_id AND claimed_at IS NOT NULL
                ORDER BY claimed_at DESC LIMIT 1
            ) prior ON TRUE
            WHERE j.status='queued' AND j.available_at<=statement_timestamp()
            ORDER BY greatest(e.available_at,prior.claimed_at),e.available_at,e.created_at,e.{key}
            LIMIT 1 FOR UPDATE OF j SKIP LOCKED"""


def claim(tx, lane, local, paid, ttl, *, blocked=()):
    scope, params = _scope(local)
    if blocked:
        scope += " AND q.project_id <> ALL(CAST(:blocked AS uuid[]))"
        params["blocked"] = list(blocked)
    table, key = lane.table, lane.key
    # If another consumer owns the first row it also owns this project's
    # turn. A recently served project rejoins behind projects already waiting,
    # without starving it when many brand-new workspaces arrive.
    row = one(
        tx,
        f"""WITH selected AS ({_due(lane, _pending(lane, scope, paid, hosted=local is None))})
        UPDATE {table} j SET status='running',claim_token=:token,claimed_at=clock_timestamp(),
            lease_until=clock_timestamp()+:ttl*interval '1 second'
            {",updated_at=now()" if lane == AUDITIONS else ""}
        FROM selected s WHERE j.project_id=s.project_id AND j.{key}=s.{key} AND j.status='queued'
        RETURNING j.*""",
        token=uuid4(),
        ttl=ttl,
        **params,
    )
    return lane.job(row) if row else None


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


@dataclass(frozen=True)
class Schedule:
    ready: frozenset[Lane]
    expired: bool
    delay: float | None


def wakeup(tx, local, capacity):
    """Distinguish runnable work, expired leases and the next future deadline.

    An expired job is a candidate for recovery now. It is never a timer.
    A row locked by another worker must not keep
    the entire scheduler awake. Notifications and the regular safety sweep
    cover locks released without a change of state.
    """
    scope, params = _scope(local)
    deadlines = []
    lanes = {}
    for lane, paid, open_slot in capacity:
        if open_slot:
            lanes[lane.kind] = lane
            pending = _pending(lane, scope, paid, hosted=local is None)
            deadlines.append(
                f"""SELECT '{lane.kind}' AS kind,
                        (SELECT min(q.available_at) FROM {lane.table} q
                         WHERE {pending} AND q.available_at>statement_timestamp()) AS future,
                        EXISTS({_due(lane, pending)}) AS due"""
            )
        if lane == CONTROL:
            continue  # One expiry index per table, shared with COMMANDS.
        # Both expiry lookups can use the ordered, partial lease index.
        running = f"FROM {lane.table} q WHERE q.status='running' AND {scope}"
        deadlines.append(
            f"""SELECT 'expiry' AS kind,
                (SELECT min(q.lease_until) {running} AND q.lease_until>statement_timestamp()) AS future,
                EXISTS(SELECT {running} AND q.lease_until<=statement_timestamp()
                       FOR UPDATE OF q SKIP LOCKED) AS due"""
        )
    row = one(
        tx,
        f"""SELECT extract(epoch FROM min(future)-statement_timestamp()) AS delay,
                bool_or(kind='expiry' AND due) AS expired,
                array_agg(kind) FILTER (WHERE due AND kind<>'expiry') AS ready
            FROM ({" UNION ALL ".join(deadlines)}) deadlines""",
        **params,
    )
    return Schedule(
        frozenset(lanes[kind] for kind in row["ready"] or ()),
        bool(row["expired"]),
        None if row["delay"] is None else float(row["delay"]),
    )
