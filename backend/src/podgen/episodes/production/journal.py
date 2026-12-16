"""Bounded head reads, immutable configuration, CAS transitions and a single runner lease."""

from contextlib import contextmanager

from podgen.domain.canonical import digest
from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.persistence.access_facts import access_facts
from podgen.persistence.database import json_text, one, query
from podgen.persistence.project_access import EVALUATION_ROLES, require_evaluation
from podgen.persistence.text_source import text_projections

from .control import ProductionPaused, ProductionSuperseded, verify
from .progress import initial_checkpoint

# Automated work is over; only review steps may change an assembled or accepted run.
FINISHED = ("assembled", "accepted")


class ProductionJournal:
    def __init__(self, repo, project, run_id, *, lease_guard=None):
        self.lease_guard = lease_guard
        self.repo, self.project, self.run_id = repo, project, run_id

    def _row(self, tx, *, lock=False, control_only=False):
        if lock and self.lease_guard is not None:
            self.lease_guard(tx)
        fields = "r.epoch,r.desired_state,r.revision" if control_only else "r.*"
        # Only an owned read snapshot can reuse the exact role joined below.
        facts = access_facts(self.repo, tx, owned_read_only=True)
        if facts is not None:
            fields += ",m.role AS reader_role"
        row = one(
            tx,
            f"""SELECT {fields} FROM episode_production_runs r
            JOIN project_members m ON m.project_id=r.project_id AND m.actor_id=:actor
            WHERE r.project_id=:p AND r.run_id=:r AND r.actor_id=:actor
              AND m.role = ANY(:roles)"""
            + (" FOR UPDATE OF r" if lock else ""),
            p=self.project,
            r=self.run_id,
            actor=self.repo.actor_id,
            roles=list(EVALUATION_ROLES),
        )
        if row is None or self.repo.purpose != "evaluation":
            raise AccessDenied()
        result = dict(row)
        if facts is not None:
            facts.roles[self.project] = dict(role=result.pop("reader_role"))
        return result

    def read(self, *, tx=None, lock=False):
        if tx is not None:
            return self._row(tx, lock=lock)
        if lock:
            raise ValueError("locking_read_requires_transaction")
        with self.repo.database.read_transaction() as connection:
            return self._row(connection)

    def prepare(self, config, *, tx=None):
        """Bind the immutable configuration in the caller's admission transaction."""
        if config.run_id != self.run_id:
            raise ContractError("episode_production_run_mismatch")
        if tx is None:
            with self.repo.database.transaction() as connection:
                return self.prepare(config, tx=connection)
        raw = config.model_dump(mode="json")
        fingerprint = digest(raw)
        require_evaluation(self.repo, tx, self.project, write=True)
        query(
            tx,
            """INSERT INTO episode_production_runs
            (project_id,run_id,actor_id,configuration,configuration_hash,progress)
            VALUES(:p,:r,:actor,CAST(:config AS jsonb),:hash,CAST(:progress AS jsonb))
            ON CONFLICT DO NOTHING""",
            p=self.project,
            r=self.run_id,
            actor=self.repo.actor_id,
            config=json_text(raw),
            hash=fingerprint,
            progress=json_text(initial_checkpoint(config)),
        )
        row = self._row(tx)
        if row["configuration_hash"] != fingerprint:
            raise Conflict("episode_run_configuration_changed")
        return row

    def _write(self, tx, row, **changes):
        if all(row[key] == value for key, value in changes.items()):
            return row
        revision = row["revision"] + 1
        fields = dict(row, **changes, revision=revision)
        updated = one(
            tx,
            """UPDATE episode_production_runs SET revision=:revision,epoch=:epoch,
            desired_state=:desired_state,status=:status,phase=:phase,
            progress=CAST(:progress AS jsonb),updated_at=now()
            WHERE project_id=:project_id AND run_id=:run_id AND revision=:previous RETURNING *""",
            **{**fields, "progress": json_text(fields["progress"]), "previous": row["revision"]},
        )
        if updated is None:
            raise ProductionSuperseded()
        query(
            tx,
            """INSERT INTO episode_production_events(project_id,run_id,revision,payload)
            VALUES(:p,:r,:revision,CAST(:payload AS jsonb))""",
            p=self.project,
            r=self.run_id,
            revision=revision,
            payload=json_text(
                dict(
                    phase=fields["phase"],
                    status=fields["status"],
                    desired_state=fields["desired_state"],
                    epoch=fields["epoch"],
                    error_code=fields["progress"].get("error_code"),
                )
            ),
        )
        return dict(updated)

    def request(self, desired, *, tx=None, settled=False, cancel_revision=None):
        if desired not in ("running", "paused"):
            raise ContractError("episode_invalid_desired_state")
        if tx is None:
            with self.repo.database.transaction() as connection:
                return self.request(desired, tx=connection, settled=settled, cancel_revision=cancel_revision)
        row = self._row(tx, lock=True)
        if row["status"] in FINISHED:
            return row
        status, epoch = row["status"], row["epoch"]
        if desired == "paused":
            if settled:
                status = "paused"
            elif status != "paused":
                status = "pause_requested"
            if cancel_revision == row["revision"] and row["desired_state"] == "paused":
                # A consumer has picked up a resume but hasn't entered claim().
                # Even a repeated pause must invalidate that pending authorization.
                epoch += 1
        return self._write(tx, row, desired_state=desired, status=status, epoch=epoch)

    def claim(self, *, resume_revision=None):
        with self.repo.database.transaction() as tx:
            row = self._row(tx, lock=True)
            if resume_revision is not None and row["revision"] != resume_revision:
                raise Conflict("episode_changed_reload_before_action")
            if row["status"] in FINISHED:
                return row
            if row["desired_state"] == "paused" and resume_revision is None:
                raise ProductionPaused()
            return self._write(
                tx,
                row,
                epoch=row["epoch"] + 1,
                desired_state="running",
                status="waiting" if row["status"] == "waiting" else "running",
            )

    def check_dispatch(self, epoch):
        with self.repo.database.read_transaction() as tx:
            row = self._row(tx, control_only=True)
        verify(epoch, row["epoch"], row["desired_state"])

    def transition(self, epoch, progress, phase, status):
        with self.repo.database.transaction() as tx:
            row = self._row(tx, lock=True)
            if row["epoch"] != epoch:
                raise ProductionSuperseded()
            if row["desired_state"] == "paused" and status in ("running", "waiting"):
                status = "pause_requested"
            return self._write(tx, row, progress=progress, phase=phase, status=status)

    def fail_wait(self, tx, row, code):
        if row["status"] != "waiting":
            raise ProductionSuperseded()
        return self._write(tx, row, status="needs_attention", progress=dict(row["progress"], error_code=code))

    def review(self, progress, status):
        """Record a review step of an assembled master; acceptance is final."""
        if status not in ("assembled", "accepted"):
            raise ContractError("episode_invalid_review_status")
        with self.repo.database.transaction() as tx:
            row = self._row(tx, lock=True)
            if (
                row["status"] not in ("assembled", "accepted")
                or row["status"] == "accepted"
                and status != "accepted"
            ):
                raise Conflict("episode_review_state_changed")
            return self._write(tx, row, progress=progress, status=status)

    @contextmanager
    def lock(self):
        with self.repo.database.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as tx:
            self._row(tx, control_only=True)
            key = f"episode-production:{self.project}:{self.run_id}"
            if not one(tx, "SELECT pg_try_advisory_lock(hashtextextended(:key,0)) held", key=key)["held"]:
                raise Conflict("episode_production_busy")
            try:
                with text_projections():
                    yield
            finally:
                query(tx, "SELECT pg_advisory_unlock(hashtextextended(:key,0))", key=key)
