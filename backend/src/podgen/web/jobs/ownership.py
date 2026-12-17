"""One live decision for a job. Only the current SQL transaction owns it."""

from podgen.episodes.production.control import ProductionPaused
from podgen.persistence.database import one

from . import transitions
from .lanes import COMMANDS, lane_for
from .transitions import DeliveryLost, binding


def claim(job, *, dispatch=False, production=False, waiting=False):
    lane = lane_for(job)
    episode = (dispatch or production or waiting) and lane == COMMANDS
    gate = transitions.owned(lane, episode=episode, write=production, waiting=waiting)
    paused = (
        "owned.desired_state='paused'"
        if dispatch and episode and job["operation"] not in ("accept", "repair")
        else "false"
    )
    sql = f"""WITH owned AS MATERIALIZED ({gate}),
        claim AS MATERIALIZED (
            SELECT owned.*,{paused} AS paused
            FROM (VALUES(1)) seed(n) LEFT JOIN owned ON true
        )"""
    return sql, binding(job)


def checked(row):
    if not row["live"]:
        raise DeliveryLost()
    if row["paused"]:
        raise ProductionPaused()
    return row


def acquire(tx, job, *, dispatch=False, production=False, waiting=False):
    sql, params = claim(job, dispatch=dispatch, production=production, waiting=waiting)
    return checked(one(tx, sql + " SELECT * FROM claim", **params))


def defer(tx, job, revision, delay, *, ready):
    """Only an unchanged episode can yield its original command."""
    gate = transitions.owned(COMMANDS, episode=True, write=True)
    row = one(
        tx,
        f"""WITH owned AS MATERIALIZED ({gate}),
            deferred AS (
                UPDATE web_commands j SET status='queued',
                    resume_revision=:revision,research_ready=:ready,available_at=clock_timestamp()+:delay*interval '1 second'
                FROM owned
                WHERE {transitions.active(COMMANDS)} AND owned.revision=:revision
                    AND owned.desired_state='running' AND owned.status='waiting' RETURNING 1
            )
            SELECT (SELECT desired_state FROM owned) AS desired_state,
                EXISTS(SELECT FROM deferred) AS deferred""",
        **binding(job),
        revision=revision,
        delay=delay,
        ready=ready,
    )
    if row["desired_state"] is None:
        raise DeliveryLost()
    return row
