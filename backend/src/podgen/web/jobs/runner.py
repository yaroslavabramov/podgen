"""Own the execution context of exactly one claim, including all dispatch checks."""

import logging
from dataclasses import dataclass
from functools import partial
from uuid import UUID

from podgen.domain.dispatch import DispatchStopped, bind
from podgen.domain.errors import ContractError, RunFailure
from podgen.persistence.repository import Repository
from podgen.persistence.session_locks import operation_locks
from podgen.persistence.text_source import text_projections

from ..diagnostics import Diagnostic
from .dispatch import checkpoint
from .execution import JobExecution
from .lanes import AUDITIONS, lane_for
from .research import poll
from .transitions import DeliveryLost, JobStopped

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class AuditionRun:
    repo: Repository
    project: UUID
    queue: JobExecution

    def progress(self, job, phase):
        self.queue.progress(job, phase)


def _produce(queue, job, repo, preview, command, audition):
    if queue.local is not None:
        from ..identity.access import local_executor

        with queue.database.read_transaction() as tx:
            if not local_executor(tx, job["project_id"], job["actor_id"]):
                raise JobStopped("job_grant_revoked")
    with (
        operation_locks(queue.database, hosted=queue.local is None),
        text_projections(),
        bind(
            lambda kind, identity: queue.dispatch(None, job, kind, identity),
            commit=lambda tx, kind, identity: queue.dispatch(tx, job, kind, identity),
            hosted=queue.local is None,
            checkpoint=partial(checkpoint, job) if queue.local is None else None,
        ),
    ):
        if preview:
            return audition(AuditionRun(repo, job["project_id"], queue), job, paid=queue.previews)
        return command(
            repo,
            job["project_id"],
            job,
            paid=queue.paid,
            delivery_guard=partial(queue.fence, job=job, production=True),
        )


def execute(queue, job, command, audition):
    repo = queue.repository(job)
    preview = lane_for(job) == AUDITIONS
    code, result = None, None
    status = "completed" if preview else "succeeded"
    try:
        if job.get("poll"):
            result = poll(queue, job, repo)
        else:
            result = _produce(queue, job, repo, preview, command, audition)
    except DeliveryLost:
        return
    except JobStopped as error:
        status, code = "interrupted", error.code
    except DispatchStopped:
        status, code = "interrupted", "job_dispatch_stopped"
    except (ContractError, RunFailure) as error:
        status, code = "failed", error.code
    except Exception as error:
        Diagnostic.EXECUTION_FAILED.log(log, logging.ERROR, error)
        status, code = "interrupted", "worker_interrupted"
    try:
        return queue.finish(job, status, code, result)
    except DeliveryLost:
        return
