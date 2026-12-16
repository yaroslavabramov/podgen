"""Lease ownership, current grants and durable handoff of waiting jobs."""

from sqlalchemy.exc import DBAPIError

from podgen.domain.errors import AccessDenied
from podgen.episodes.production.control import ProductionPaused
from podgen.episodes.production.journal import ProductionJournal
from podgen.persistence.database import json_text, one
from podgen.persistence.repository import Repository

from ..funding import FundingDenied
from ..identity.access import authorize_job
from . import scheduling, transitions
from .scheduling import AUDITIONS, COMMANDS, lane_for
from .transitions import JobStopped, LeaseLost, binding


class Queue:
    def __init__(
        self,
        database,
        objects,
        *,
        local=None,
        funding=None,
        paid=False,
        previews=False,
        lease_seconds=120,
        poll_seconds=15,
    ):
        if (local is None) == (funding is None):
            raise ValueError("choose_local_scope_or_hosted_funding")
        if lease_seconds <= 0 or poll_seconds <= 0:
            raise ValueError("invalid_worker_intervals")
        self.database, self.objects = database, objects
        self.local, self.funding = local, funding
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

    def _fund(self, tx, job, kind=None, identity=None):
        if self.funding is not None:
            try:
                self.funding.verify(tx, job, kind=kind, identity=identity)
            except FundingDenied as error:
                raise JobStopped(error.code) from None

    def _check_claim(self, tx, job):
        if not job:
            return None
        try:
            self._authorize(tx, job)
            self._fund(tx, job)
        except JobStopped as error:
            transitions.finish(tx, job, self.funding, "interrupted", error.code)
            return None
        return job

    def claim(self, lane=COMMANDS):
        if lane == AUDITIONS and not self.previews:
            return None
        # SKIP LOCKED covers queue rows. A grant change or settlement can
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

    def next_delay(self, available):
        capacity = (
            (COMMANDS, self.paid, COMMANDS in available),
            (AUDITIONS, self.previews, self.previews and AUDITIONS in available),
        )
        with scheduling.transaction(self.database, self.lease_seconds) as tx:
            delay, expired = scheduling.wakeup(tx, self.local, capacity)
            if expired:
                self._reap(tx)
        return delay

    def _reap(self, tx):
        expired = scheduling.expired(tx, COMMANDS, self.local) + scheduling.expired(tx, AUDITIONS, self.local)
        # Reapers may settle different lanes of the same workspaces. Acquire
        # wallets in a stable order and defer only the busy ones.
        for job in sorted(expired, key=lambda j: j["project_id"]):
            try:
                with tx.begin_nested():
                    transitions.finish(
                        tx, job, self.funding, "interrupted", "worker_interrupted", expired=True
                    )
            except DBAPIError as error:
                if getattr(error.orig, "sqlstate", None) != "55P03":
                    raise

    def fence(self, tx, job, *, dispatch=False, production=False):
        """Lock in admission order: grant, original lease, episode control."""
        self._authorize(tx, job)
        lane = lane_for(job)
        episode = (dispatch or production) and lane == COMMANDS
        row = one(
            tx,
            transitions.lease(lane, episode=episode, write=production),
            **binding(job),
        )
        if not row:
            raise LeaseLost()
        if (
            dispatch
            and episode
            and row["desired_state"] == "paused"
            and job["operation"] not in ("accept", "repair")
        ):
            raise ProductionPaused()
        return row["lease_until"]

    def dispatch(self, tx, job, kind, identity):
        if tx is None:
            with self.database.transaction() as connection:
                self.dispatch(connection, job, kind, identity)
            return
        deadline = self.fence(tx, job, dispatch=True)
        if self.funding is not None:
            self._fund(tx, job, kind, identity)
            # The row is still locked, but a wait on the global spending gate
            # or the purchase can outlast the lease. Roll back both inserts.
            if not one(tx, "SELECT 1 WHERE clock_timestamp() < :deadline", deadline=deadline):
                raise LeaseLost()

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
                    # The terminal UPDATE itself checks the original live token.
                    self._authorize(tx, job)
                except JobStopped as error:
                    return transitions.finish(tx, job, self.funding, "interrupted", error.code)
                if (
                    lane_for(job) == COMMANDS
                    and result
                    and result.get("status") in ("waiting", "pause_requested")
                ):
                    return self._handoff(tx, job, result)
            return transitions.finish(tx, job, self.funding, status, code, result)

    def _handoff(self, tx, job, result):
        row = one(tx, transitions.lease(COMMANDS, episode=True, write=True), **binding(job))
        if not row:
            raise LeaseLost()
        if row["desired_state"] == "paused":
            journal = ProductionJournal(self.repository(job), job["project_id"], job["run_id"])
            paused = journal.request("paused", tx=tx, settled=True)
            return transitions.finish(tx, job, self.funding, "succeeded", result=paused)
        if row["revision"] != result["revision"] or row["status"] != "waiting":
            return transitions.finish(tx, job, self.funding, "interrupted", "episode_state_changed")
        transitions.defer(tx, job, row["revision"], self.poll_seconds)
        return None
