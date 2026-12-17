"""Immutable SQL publication under one project fence and a locked membership."""

from random import uniform
from time import monotonic, sleep

from sqlalchemy.exc import DBAPIError

from podgen.domain.dispatch import authorize_intent

from .project_access import lock_project
from .publication_scope import publication_scope
from .read_authorization import authorized_read, before_publication

MAX_ATTEMPTS = 12
MAX_WRITES = 3
RETRY_WINDOW_SECONDS = 2


def archive_write(repo, project, write, *, acquire=None):
    """Publish after one full check; project/member locks serialize supported withdrawals.

    A combined write can acquire the same LOCK_MEMBER fence in its own
    statement and pass the locked role and statement result to the finisher.
    Neither callback may perform I/O outside PostgreSQL. A serialization
    retry repeats only rolled-back metadata work.
    """
    before_publication(repo)
    deadline = monotonic() + RETRY_WINDOW_SECONDS
    writes = 0
    for attempt in range(MAX_ATTEMPTS):
        committing = False
        try:
            with repo.database.snapshot_transaction() as tx:
                if acquire is None:
                    member = lock_project(tx, project, actor=repo.actor_id)
                else:
                    member, result = acquire(tx)
                with (
                    publication_scope(tx, project, repo.actor_id, member) as publication,
                    authorized_read(repo, tx),
                ):
                    repo._read_authorization.get().write_projects.add(project)
                    writes += 1
                    result = write(tx) if acquire is None else write(tx, result)
                    publication.sync()
                confirm = authorize_intent(tx)
                # Never replay a callback once COMMIT may have succeeded.
                committing = True
            if confirm is not None:
                confirm()
            publication.committed()
            return result
        except DBAPIError as error:
            remaining = deadline - monotonic()
            if (
                committing
                or error.connection_invalidated
                or getattr(error.orig, "sqlstate", None) != "40001"
                or writes >= MAX_WRITES
                or attempt + 1 >= MAX_ATTEMPTS
                or remaining <= 0
            ):
                raise
            # Writers racing on one fence otherwise retry in lockstep. Back off
            # only after rollback and returning this connection to the pool.
            sleep(uniform(0, min(0.005 * 2**attempt, 0.2, remaining)))
