"""Queue transitions are conditional writes in the same transaction as settlement."""

from podgen.domain.dispatch import DispatchStopped
from podgen.domain.errors import Conflict
from podgen.persistence.database import json_text, one

from .scheduling import AUDITIONS, COMMANDS, lane_for


class JobStopped(DispatchStopped):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


class LeaseLost(JobStopped):
    def __init__(self):
        super().__init__("worker_lease_lost")


def binding(job):
    return dict(p=job["project_id"], a=job["actor_id"], id=job[lane_for(job).key], token=job["claim_token"])


def active(lane, *, expired=False):
    return f"""j.project_id=:p AND j.actor_id=:a AND j.{lane.key}=:id
        AND j.status='running' AND j.claim_token=:token
        AND j.lease_until {"<=" if expired else ">"} clock_timestamp()"""


def renew(tx, job, ttl):
    lane = lane_for(job)
    return bool(
        one(
            tx,
            f"""UPDATE {lane.table} j SET lease_until=clock_timestamp()+:ttl*interval '1 second'
                WHERE {active(lane)} RETURNING 1""",
            ttl=ttl,
            **binding(job),
        )
    )


def defer(tx, job, revision, delay):
    if not one(
        tx,
        f"""UPDATE web_commands j SET status='queued',claim_token=NULL,lease_until=NULL,
            resume_revision=:revision,available_at=clock_timestamp()+:delay*interval '1 second'
            WHERE {active(COMMANDS)} RETURNING 1""",
        revision=revision,
        delay=delay,
        **binding(job),
    ):
        raise LeaseLost()


def finish(tx, job, funding, status, code=None, result=None, *, expired=False):
    lane = lane_for(job)
    if status == "cancelled":
        predicate = f"j.project_id=:p AND j.actor_id=:a AND j.{lane.key}=:id AND j.status='queued'"
    else:
        predicate = active(lane, expired=expired)
    fields = "finished_at=now()"
    if lane == AUDITIONS:
        fields = """updated_at=now(),result=CAST(:result AS jsonb),
            confirmation_version=confirmation_version+CASE WHEN :status IN ('cancelled','interrupted')
            THEN 1 ELSE 0 END"""
    row = one(
        tx,
        f"""UPDATE {lane.table} j SET status=:status,error_code=:code,claim_token=NULL,
            lease_until=NULL,{fields} WHERE {predicate} RETURNING j.*""",
        status=status,
        code=code,
        result=json_text(result) if lane == AUDITIONS and result is not None else None,
        **binding(job),
    )
    if not row:
        if status == "cancelled":
            raise Conflict("job_not_queued")
        raise LeaseLost()
    if funding is not None:
        funding.close(tx, job, status, code, result)
    return dict(row)
