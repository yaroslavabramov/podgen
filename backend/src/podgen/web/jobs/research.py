"""A pending provider job occupies a worker only for one observation."""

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
    row = ownership.acquire(tx, job, funding=queue.funding, dispatch=True, production=failing, waiting=True)
    if (
        row["revision"] != job["resume_revision"]
        or row["status"] != "waiting"
        or row["research"] != job["poll"]
        or (not failing and row["cursor"] != job["cursor"])
    ):
        raise JobStopped("episode_state_changed")
    return row


def poll(queue, job, repo):
    """Resume production only once its input is available. Never reissue a failed GET."""
    project, expected = job["project_id"], job["poll"]
    child = ResearchJournal(repo, project, UUID(expected["run_id"]))
    try:
        result = observe(
            child,
            expected["provider_job_id"],
            cursor=job["cursor"],
            provider=providers.research_provider,
            authorize=lambda tx: _current(queue, tx, job),
        )
        if result is None:
            return None
        state = research.checked_state(result)
        if state["state"] == "in_progress":
            return dict(status="waiting", revision=job["resume_revision"])
        # A terminal receipt is already committed. The normal entry point
        # processes that receipt even if this worker dies before it can resume.
        return None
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
