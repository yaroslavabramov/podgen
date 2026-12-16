"""One live decision for a job. Only the current SQL transaction owns it."""

from podgen.episodes.production.control import ProductionPaused
from podgen.persistence.database import one

from ..funding import FundingDenied, execution
from ..identity.access import job_grant
from . import transitions
from .scheduling import COMMANDS, lane_for
from .transitions import JobStopped, LeaseLost, binding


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


def acquire(tx, job, *, funding=None, dispatch=False, production=False, waiting=False):
    """Lock the grant before the original lease and any production row.

    Read-only observations need evidence of a held purchase. Only a physical
    send reserves money, under the separate locked spending gate.
    """
    grant, params = permission(job)
    lane = lane_for(job)
    episode = (dispatch or production or waiting) and lane == COMMANDS
    lease = transitions.lease(lane, episode=episode, write=production, authorized=True, waiting=waiting)
    check = funding is not None and job["operation"] != "accept"
    fields = join = ""
    if check:
        purchase, arguments = execution.purchase_query(job, lock=False)
        params.update(arguments)
        fields = ",funds.purchase_key,funds.state,funds.terms"
        join = f"""LEFT JOIN ({purchase}
            AND EXISTS (SELECT FROM owned) FOR SHARE OF p) funds ON true"""
    row = one(
        tx,
        f"""WITH permitted AS MATERIALIZED ({grant}), owned AS MATERIALIZED ({lease})
        SELECT EXISTS (SELECT FROM permitted) AS granted,owned.*,
               clock_timestamp() < owned.lease_until AS live{fields}
        FROM (VALUES(1)) seed(n) LEFT JOIN owned ON true {join}""",
        **(params | binding(job)),
    )
    if not row["granted"]:
        raise JobStopped("job_grant_revoked")
    if not row["live"]:
        raise LeaseLost()
    if (
        dispatch
        and episode
        and row["desired_state"] == "paused"
        and job["operation"] not in ("accept", "repair")
    ):
        raise ProductionPaused()
    if check:
        try:
            execution.check_hold(funding.policy, job, row)
        except FundingDenied as error:
            raise JobStopped(error.code) from None
    return row


def defer(tx, job, revision, delay):
    """Only an unchanged, authorized episode can yield its original command."""
    grant, params = permission(job)
    gate = transitions.lease(COMMANDS, episode=True, write=True, authorized=True)
    row = one(
        tx,
        f"""WITH permitted AS MATERIALIZED ({grant}), owned AS MATERIALIZED ({gate}),
            deferred AS (
                UPDATE web_commands j SET status='queued',claim_token=NULL,lease_until=NULL,
                    resume_revision=:revision,available_at=clock_timestamp()+:delay*interval '1 second'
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
    )
    if not row["granted"]:
        raise JobStopped("job_grant_revoked")
    if row["desired_state"] is None:
        raise LeaseLost()
    return row
