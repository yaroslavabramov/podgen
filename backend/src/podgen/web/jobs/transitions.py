"""JobExecution transitions are conditional writes bound to the current claim."""

from podgen.domain.dispatch import DispatchStopped
from podgen.domain.errors import Conflict
from podgen.persistence.database import json_text, one, query

from .lanes import AUDITIONS, OWNER, lane_for, scope_filter


class JobStopped(DispatchStopped):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


class DeliveryLost(JobStopped):
    def __init__(self):
        super().__init__("delivery_lost")


def binding(job):
    return dict(
        p=job["project_id"],
        a=job["actor_id"],
        id=job[lane_for(job).key],
        delivery=job["delivery_id"],
        worker=job.get("worker_id"),
    )


def active(lane):
    return f"""j.project_id=:p AND j.actor_id=:a AND j.{lane.key}=:id
        AND j.status='running' AND j.delivery_id=:delivery"""


def owned(lane, *, episode=False, write=False, waiting=False):
    fields = ",r.status,r.revision,r.desired_state" if episode else ""
    if write and episode and not waiting:
        fields = ",r.*"
    if waiting:
        fields += """,r.progress->'research_status' AS research,
            (SELECT h.projection #>> '{current,key}' FROM hosted_research_heads h
             WHERE h.project_id=r.project_id
             AND h.run_id=CAST(r.progress #>> '{research_status,run_id}' AS uuid)) AS cursor"""
    join = "JOIN episode_production_runs r USING(project_id,run_id,actor_id)" if episode else ""
    lock = "UPDATE" if write else "SHARE"
    return f"""SELECT true AS live{fields} FROM {lane.table} j {join}
        WHERE {active(lane)} AND {OWNER} FOR {lock}"""


def finish(tx, job, status, code=None, result=None):
    lane = lane_for(job)
    if status == "cancelled":
        predicate = f"j.project_id=:p AND j.actor_id=:a AND j.{lane.key}=:id AND j.status='queued'"
    else:
        predicate = f"{active(lane)} AND {OWNER}"
    fields = "finished_at=now()"
    if lane == AUDITIONS:
        fields = """updated_at=now(),result=CAST(:result AS jsonb),
            confirmation_version=confirmation_version+CASE WHEN :status IN ('cancelled','interrupted')
            THEN 1 ELSE 0 END"""
    row = one(
        tx,
        f"""UPDATE {lane.table} j SET status=:status,error_code=:code,{fields} WHERE {predicate} RETURNING j.*""",
        status=status,
        code=code,
        result=json_text(result) if lane == AUDITIONS and result is not None else None,
        **binding(job),
    )
    if not row:
        if status == "cancelled":
            raise Conflict("job_not_queued")
        raise DeliveryLost()
    return dict(row)


def _interruption(lane):
    if lane == AUDITIONS:
        return "updated_at=now(),result=NULL,confirmation_version=confirmation_version+1"
    return "finished_at=now()"


def reject(tx, lane, delivery_id, worker_id):
    query(
        tx,
        f"""UPDATE {lane.table} SET status='interrupted',error_code='job_admission_failed',{_interruption(lane)}
            WHERE delivery_id=:delivery AND status='queued' AND {OWNER}""",
        delivery=delivery_id,
        worker=worker_id,
    )


def recover(tx, lane, local):
    """Only work that never started can be delivered again."""
    scope, params = scope_filter(local)
    # A new delivery ID keeps a late Procrastinate acknowledgement from
    # touching the replacement. The admission trigger creates it atomically.
    for status, changes in (
        ("queued", "available_at=clock_timestamp()"),
        ("running", f"status='interrupted',error_code='worker_interrupted',{_interruption(lane)}"),
    ):
        query(
            tx,
            f"""WITH lost AS (
                SELECT q.delivery_id FROM {lane.table} q
                WHERE q.status=:status AND {scope}
                AND NOT EXISTS (SELECT FROM procrastinate_jobs d WHERE d.id=q.delivery_id
                    AND (d.status='doing' OR (d.status='todo' AND q.status='queued')))
                LIMIT 32 FOR UPDATE OF q SKIP LOCKED
            )
            UPDATE {lane.table} SET {changes}
            WHERE delivery_id IN (SELECT delivery_id FROM lost)""",
            status=status,
            **params,
        )
