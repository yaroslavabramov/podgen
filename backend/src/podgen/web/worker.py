"""Durable serial command consumer. Interrupted work is never implicitly resubmitted."""

import logging
from threading import Event, Thread

from podgen.domain.errors import Conflict, ContractError
from podgen.persistence.database import one, query
from podgen.runtime.evaluation.contracts import RunFailure

from .commands import execute

log = logging.getLogger(__name__)


class Worker:
    def __init__(self, store, *, paid=False, executor=execute, auditions=None):
        self.store, self.paid, self.executor = store, paid, executor
        self.auditions = auditions
        self.stop = Event()
        self.thread = Thread(target=self.run, name="podgen-web-worker", daemon=True)
        self.fence = None
        self.key = f"web-worker:{store.project}:{store.repo.actor_id}"

    def start(self):
        """Fail server startup if another process owns its command consumer."""
        store = self.store
        self.fence = store.repo.database.engine.connect().execution_options(isolation_level="AUTOCOMMIT")
        try:
            if not one(self.fence, "SELECT pg_try_advisory_lock(hashtextextended(:k,0)) held", k=self.key)[
                "held"
            ]:
                raise Conflict("web_worker_already_running")
            with store.repo.database.transaction() as tx:
                store.authorize(tx, write=True)
                query(
                    tx,
                    """UPDATE web_commands SET status='interrupted',error_code='worker_interrupted',
                  finished_at=now() WHERE project_id=:p AND actor_id=:a AND status='running'""",
                    p=store.project,
                    a=store.repo.actor_id,
                )
                if self.auditions is not None:
                    self.auditions.recover(tx)
        except BaseException:
            self.fence.close()
            raise
        self.thread.start()

    def finish(self, job, status, code=None):
        with self.store.repo.database.transaction() as tx:
            query(
                tx,
                """UPDATE web_commands SET status=:status,error_code=:code,finished_at=now()
              WHERE project_id=:p AND command_id=:id AND status='running'""",
                p=self.store.project,
                id=job["command_id"],
                status=status,
                code=code,
            )

    def claim(self):
        store = self.store
        with store.repo.database.transaction() as tx:
            store.authorize(tx, write=True)
            row = one(
                tx,
                """UPDATE web_commands SET status='running' WHERE (project_id,command_id) IN
              (SELECT project_id,command_id FROM web_commands
               WHERE project_id=:p AND actor_id=:a AND status='queued'
               ORDER BY created_at,command_id FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *""",
                p=store.project,
                a=store.repo.actor_id,
            )
            return dict(row) if row else None

    def run(self):
        store = self.store
        try:
            while not self.stop.is_set():
                # Losing the fencing connection must stop consumption before another claim.
                one(self.fence, "SELECT 1")
                job = self.claim()
                if job is None and self.auditions is not None:
                    audition = self.auditions.claim()
                    if audition is not None:
                        try:
                            self.auditions.execute(audition)
                        except ContractError as error:
                            self.auditions.finish(audition, "failed", error.code)
                        except Exception:
                            log.exception("Audition failed; paid work remains in its native journals")
                            self.auditions.finish(audition, "failed", "audition_failed")
                        continue
                if job is None:
                    self.stop.wait(1)
                    continue
                try:
                    self.executor(store.repo, store.project, job, paid=self.paid)
                except (ContractError, RunFailure) as error:
                    self.finish(job, "failed", error.code)
                except Exception:
                    log.exception("Episode command failed; completed work remains in the production journal")
                    self.finish(job, "failed", "operation_failed_inspect_server_log")
                else:
                    self.finish(job, "succeeded")
        except Exception:
            log.exception("Command consumer stopped; restart to reconcile interrupted work")
        finally:
            try:
                query(self.fence, "SELECT pg_advisory_unlock(hashtextextended(:k,0))", k=self.key)
            finally:
                self.fence.close()

    def close(self):
        self.stop.set()
        # Never interrupt a paid provider call. Process termination is surfaced on the next startup.
        self.thread.join(timeout=2)
