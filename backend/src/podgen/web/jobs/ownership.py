"""One live decision for a job. Only the current SQL transaction owns it."""

from podgen.episodes.production.control import ProductionPaused
from podgen.persistence.database import one

from ..identity.access import job_grant
from . import transitions
from .lanes import COMMANDS, lane_for
from .transitions import DeliveryLost, JobStopped, binding


def permission(job):
    try:
        return job_grant(
            job["project_id"],
            job["actor_id"],
            job["initiator_id"],
            job["operation"],
            grant_revision=job["grant_revision"],
            lock=True,
        )
    except PermissionError:
        raise JobStopped("job_grant_revoked") from None


def acquire(tx, job, *, dispatch=False, production=False, waiting=False):
    """Lock the grant before the delivery and any production row."""
    grant, params = permission(job)
    lane = lane_for(job)
    episode = (dispatch or production or waiting) and lane == COMMANDS
    gate = transitions.owned(lane, episode=episode, write=production, waiting=waiting)
    row = one(
        tx,
        f"""WITH permitted AS MATERIALIZED ({grant}), owned AS MATERIALIZED ({gate})
        SELECT EXISTS (SELECT FROM permitted) AS granted,owned.*
        FROM (VALUES(1)) seed(n) LEFT JOIN owned ON true""",
        **(params | binding(job)),
    )
    if not row["granted"]:
        raise JobStopped("job_grant_revoked")
    if not row["live"]:
        raise DeliveryLost()
    if (
        dispatch
        and episode
        and row["desired_state"] == "paused"
        and job["operation"] not in ("accept", "repair")
    ):
        raise ProductionPaused()
    return row


def defer(tx, job, revision, delay, *, ready):
    """Only an unchanged, authorized episode can yield its original command."""
    grant, params = permission(job)
    gate = transitions.owned(COMMANDS, episode=True, write=True)
    row = one(
        tx,
        f"""WITH permitted AS MATERIALIZED ({grant}), owned AS MATERIALIZED ({gate}),
            deferred AS (
                UPDATE web_commands j SET status='queued',
                    resume_revision=:revision,research_ready=:ready,available_at=clock_timestamp()+:delay*interval '1 second'
                FROM owned
                WHERE {transitions.active(COMMANDS)} AND owned.revision=:revision
                    AND owned.desired_state='running' AND owned.status='waiting' RETURNING 1
            )
            SELECT EXISTS(SELECT FROM permitted) AS granted,
                (SELECT desired_state FROM owned) AS desired_state,
                EXISTS(SELECT FROM deferred) AS deferred""",
        **(params | binding(job)),
        revision=revision,
        delay=delay,
        ready=ready,
    )
    if not row["granted"]:
        raise JobStopped("job_grant_revoked")
    if row["desired_state"] is None:
        raise DeliveryLost()
    return row
