"""A pending provider job occupies a worker only for one observation."""

from contextlib import nullcontext
from uuid import UUID

from podgen.domain.errors import ContractError
from podgen.episodes.production import providers, research
from podgen.episodes.production.control import ProductionPaused
from podgen.episodes.production.journal import ProductionJournal
from podgen.research.hosted.journal import ResearchJournal
from podgen.research.hosted.monitor import observe

from . import ownership
from .transitions import JobStopped


def _current(queue, tx, job, *, failing=False):
    row = ownership.acquire(tx, job, dispatch=True, production=failing, waiting=True)
    if (
        row["revision"] != job["resume_revision"]
        or row["status"] != "waiting"
        or row["research"] != job["poll"]
        or (not failing and row["cursor"] != job["cursor"])
    ):
        raise JobStopped("episode_state_changed")
    return row


def poll(queue, job, repo):
    """Return a committed observation to the queue. This slot never enters production."""
    project, expected = job["project_id"], job["poll"]
    child = ResearchJournal(repo, project, UUID(expected["run_id"]))
    try:
        with child.lock() if queue.local is not None else nullcontext():
            result = observe(
                child,
                expected["provider_job_id"],
                cursor=job["cursor"],
                provider=providers.research_observer,
                authorize=lambda tx: _current(queue, tx, job),
            )
        if result is not None and research.checked_state(result)["state"] == "in_progress":
            return dict(status="waiting", revision=job["resume_revision"])
        return dict(status="research_ready", revision=job["resume_revision"])
    except ProductionPaused:
        return dict(status="pause_requested")
    except ContractError as error:
        parent = ProductionJournal(repo, project, job["run_id"])
        with queue.database.transaction() as tx:
            try:
                _current(queue, tx, job, failing=True)
            except ProductionPaused:
                return dict(status="pause_requested")
            row = parent.read(tx=tx, lock=True)
            parent.fail_wait(tx, row, error.code)
        raise
