"""Delivery ownership and handoff of waiting jobs."""

from podgen.episodes.production.journal import ProductionJournal
from podgen.persistence.database import json_text, one
from podgen.persistence.repository import Repository

from . import dispatch as provider_dispatch
from . import lanes, ownership, transitions
from .lanes import AUDITIONS, COMMANDS, CONTROL, lane_for
from .transitions import DeliveryLost, binding


class JobExecution:
    def __init__(
        self,
        database,
        objects,
        *,
        local=None,
        paid=False,
        previews=False,
        poll_seconds=15,
    ):
        if poll_seconds <= 0:
            raise ValueError("invalid_worker_intervals")
        self.database, self.objects = database, objects
        self.local = local
        self.paid, self.previews = paid, previews
        self.poll_seconds = poll_seconds

    def repository(self, job):
        # activate() matches both IDs against the immutable workspace. Local
        # installations instead use the CLI actor's live project membership.
        return Repository(
            self.database,
            self.objects,
            job["actor_id"],
            purpose="evaluation",
            workspace_id=job["project_id"] if self.local is None else None,
        )

    def _check_claim(self, tx, job):
        if not job or job["kind"] != CONTROL.kind or job["operation"] == "accept":
            return job
        claim = ownership.acquire(tx, job, waiting=True)
        if (
            claim["revision"] == job["resume_revision"]
            and claim["status"] == "waiting"
            and claim["desired_state"] == "running"
            and (claim["research"] or {}).get("state") == "in_progress"
            and claim["research"].get("provider_job_id")
        ):
            job["poll"] = claim["research"]
            job["cursor"] = claim["cursor"]
            return job
        self._handoff(tx, job, dict(status="research_ready", revision=job["resume_revision"]))
        return None

    def start(self, lane, delivery_id, worker_id):
        with lanes.transaction(self.database) as tx:
            job = lanes.activate(tx, lane, self.local, delivery_id, worker_id)
            return self._check_claim(tx, job)

    def reject(self, lane, delivery_id, worker_id):
        """A failed start may only settle its own still-pending delivery."""
        with lanes.transaction(self.database) as tx:
            transitions.reject(tx, lane, delivery_id, worker_id)

    def recover(self):
        from .delivery import recover

        with lanes.transaction(self.database) as tx:
            recover(tx, self.local)
            for lane in (COMMANDS, AUDITIONS):
                transitions.recover(tx, lane, self.local)

    def fence(self, tx, job, *, dispatch=False, production=False):
        claim = ownership.acquire(tx, job, dispatch=dispatch, production=production)
        if production:
            return {key: value for key, value in claim.items() if key not in ("live", "paused")}

    def dispatch(self, tx, job, kind, identity):
        if tx is None:
            with self.database.transaction() as connection:
                self.dispatch(connection, job, kind, identity)
            return
        if self.local is not None:
            self.fence(tx, job, dispatch=True)
        else:
            provider_dispatch.authorize(tx, job, kind, identity)

    def progress(self, job, phase):
        if phase not in ("writing", "recording"):
            raise ValueError("unknown_audition_phase")
        with self.database.transaction() as tx:
            if not one(
                tx,
                f"""UPDATE web_auditions j SET result=CAST(:result AS jsonb),updated_at=now()
                    WHERE {transitions.active(AUDITIONS)} AND {lanes.OWNER} RETURNING 1""",
                result=json_text(dict(phase=phase)),
                **binding(job),
            ):
                raise DeliveryLost()

    def finish(self, job, status, code=None, result=None):
        with self.database.transaction() as tx:
            if (
                status in ("succeeded", "completed")
                and lane_for(job) == COMMANDS
                and result
                and result.get("status") in ("waiting", "pause_requested", "research_ready")
            ):
                return self._handoff(tx, job, result)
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
