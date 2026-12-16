"""Lease ownership, current grants and durable handoff of waiting jobs."""

from sqlalchemy.exc import DBAPIError

from podgen.domain.errors import AccessDenied
from podgen.episodes.production.journal import ProductionJournal
from podgen.persistence.database import json_text, one
from podgen.persistence.repository import Repository

from ..identity.access import authorize_job
from . import dispatch as provider_dispatch
from . import ownership, scheduling, transitions
from .scheduling import AUDITIONS, COMMANDS, CONTROL, lane_for
from .transitions import JobStopped, LeaseLost, binding


class Queue:
    def __init__(
        self,
        database,
        objects,
        *,
        local=None,
        limits=None,
        paid=False,
        previews=False,
        lease_seconds=120,
        poll_seconds=15,
    ):
        if local is None and (paid or previews) and limits is None:
            raise ValueError("generation_limits_required")
        if lease_seconds <= 0 or poll_seconds <= 0:
            raise ValueError("invalid_worker_intervals")
        self.database, self.objects = database, objects
        self.local, self.limits = local, limits
        self.paid, self.previews = paid, previews
        self.lease_seconds, self.poll_seconds = lease_seconds, poll_seconds

    def repository(self, job):
        return Repository(self.database, self.objects, job["actor_id"], purpose="evaluation")

    def _authorize(self, tx, job):
        try:
            authorize_job(
                tx,
                job["project_id"],
                job["actor_id"],
                job["initiator_id"],
                job["operation"],
                grant_revision=job["grant_revision"],
                lock=True,
            )
        except (AccessDenied, PermissionError):
            raise JobStopped("job_grant_revoked") from None

    def _check_claim(self, tx, job):
        if not job:
            return None
        try:
            waiting = job["kind"] == CONTROL.kind and job["operation"] != "accept"
            claim = ownership.acquire(tx, job, waiting=waiting)
            if (
                waiting
                and claim["revision"] == job["resume_revision"]
                and claim["status"] == "waiting"
                and claim["desired_state"] == "running"
                and (claim["research"] or {}).get("state") == "in_progress"
                and claim["research"].get("provider_job_id")
            ):
                job["poll"] = claim["research"]
                job["cursor"] = claim["cursor"]
            elif waiting:
                # Even a missing/advanced observation must never open the studio here.
                self._handoff(tx, job, dict(status="research_ready", revision=job["resume_revision"]))
                return None
        except JobStopped as error:
            transitions.finish(tx, job, "interrupted", error.code)
            return None
        return job

    def claim(self, lane=COMMANDS):
        if lane == AUDITIONS and not self.previews:
            return None
        # SKIP LOCKED covers queue rows. A grant change can
        # still block after selection. Roll back that claim and give another
        # workspace a turn before returning to the other lane and heartbeats.
        blocked = []
        while len(blocked) < 8:
            job = None
            try:
                with scheduling.transaction(self.database, self.lease_seconds) as tx:
                    job = scheduling.claim(
                        tx,
                        lane,
                        self.local,
                        self.paid or lane == AUDITIONS,
                        self.lease_seconds,
                        blocked=blocked,
                    )
                    return self._check_claim(tx, job)
            except DBAPIError as error:
                if getattr(error.orig, "sqlstate", None) == "55P03" and job:
                    blocked.append(job["project_id"])
                    continue
                # Two snapshots can disagree on which job just became due.
                diag = getattr(error.orig, "diag", None)
                if getattr(diag, "constraint_name", None) == lane.table + "_running":
                    return None
                raise
        return None

    def renew(self, jobs):
        with scheduling.transaction(self.database, self.lease_seconds) as tx:
            return [job for job in jobs if not transitions.renew(tx, job, self.lease_seconds)]

    def schedule(self, available):
        capacity = (
            (CONTROL, self.paid, CONTROL in available),
            (COMMANDS, self.paid, COMMANDS in available),
            (AUDITIONS, self.previews, self.previews and AUDITIONS in available),
        )
        with scheduling.transaction(self.database, self.lease_seconds) as tx:
            schedule = scheduling.wakeup(tx, self.local, capacity)
        if schedule.expired:
            with scheduling.transaction(self.database, self.lease_seconds) as tx:
                for lane in (COMMANDS, AUDITIONS):
                    for job in scheduling.expired(tx, lane, self.local):
                        transitions.finish(tx, job, "interrupted", "worker_interrupted", expired=True)
        return schedule

    def fence(self, tx, job, *, dispatch=False, production=False):
        return ownership.acquire(tx, job, dispatch=dispatch, production=production)["lease_until"]

    def dispatch(self, tx, job, kind, identity):
        if tx is None:
            with self.database.transaction() as connection:
                self.dispatch(connection, job, kind, identity)
            return
        deadline = self.fence(tx, job, dispatch=True)
        if self.local is None:
            provider_dispatch.authorize(tx, job, kind, identity, self.limits, deadline)

    def progress(self, job, phase):
        if phase not in ("writing", "recording"):
            raise ValueError("unknown_audition_phase")
        with self.database.transaction() as tx:
            self._authorize(tx, job)
            if not one(
                tx,
                f"""UPDATE web_auditions j SET result=CAST(:result AS jsonb),updated_at=now()
                    WHERE {transitions.writable(AUDITIONS)} RETURNING 1""",
                result=json_text(dict(phase=phase)),
                **binding(job),
            ):
                raise LeaseLost()

    def finish(self, job, status, code=None, result=None):
        with self.database.transaction() as tx:
            if status in ("succeeded", "completed"):
                try:
                    if (
                        lane_for(job) == COMMANDS
                        and result
                        and result.get("status") in ("waiting", "pause_requested", "research_ready")
                    ):
                        return self._handoff(tx, job, result)
                    self._authorize(tx, job)
                except LeaseLost:
                    raise
                except JobStopped as error:
                    return transitions.finish(tx, job, "interrupted", error.code)
            return transitions.finish(tx, job, status, code, result)

    def _handoff(self, tx, job, result):
        ready = result["status"] == "research_ready"
        row = ownership.defer(tx, job, result.get("revision"), 0 if ready else self.poll_seconds, ready=ready)
        if row["deferred"]:
            return None
        if row["desired_state"] == "paused":
            journal = ProductionJournal(self.repository(job), job["project_id"], job["run_id"])
            paused = journal.request("paused", tx=tx, settled=True)
            return transitions.finish(tx, job, "succeeded", result=paused)
        return transitions.finish(tx, job, "interrupted", "episode_state_changed")
