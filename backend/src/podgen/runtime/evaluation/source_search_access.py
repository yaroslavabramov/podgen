"""Live source authorization and withdrawal serialization for project-local retrieval projections."""

from contextlib import contextmanager

from podgen.domain.errors import AccessDenied
from podgen.persistence.access_facts import access_facts
from podgen.persistence.database import one, query
from podgen.persistence.read_authorization import authorized_read
from podgen.persistence.source_access import authorized_source_hashes


class IndexAccess:
    def __init__(self, journal, shared_input_ref):
        self.journal, self.reference = journal, shared_input_ref
        self.source_hashes = set()
        self.admission_references = []
        self.run_id = None

    @contextmanager
    def transaction(self):
        from podgen.persistence.execution.inputs import refresh_stale
        from podgen.persistence.execution.live import StaleInputs

        for attempt in range(3):
            yielded = False
            try:
                with self._transaction() as current:
                    yielded = True
                    yield current
                return
            except StaleInputs as stale:
                if yielded or attempt == 2:
                    raise
                refresh_stale(self.journal.repo, stale.project, stale.set_ids)

    @contextmanager
    def _transaction(self):
        journal = self.journal
        with journal.repo.database.transaction() as tx:
            # Same ordering as immutable archive publication and supported content withdrawal.
            query(tx, "SELECT project_id FROM projects WHERE project_id=:p FOR SHARE", p=journal.project)
            member = one(
                tx,
                "SELECT role FROM project_members WHERE project_id=:p AND actor_id=:a FOR SHARE",
                p=journal.project,
                a=journal.repo.actor_id,
            )
            with authorized_read(journal.repo, tx):
                facts = access_facts(journal.repo, tx)
                facts.roles[journal.project] = dict(member) if member is not None else None
                journal.authorize(tx)
                if self.run_id is not None:
                    from podgen.persistence.execution.live import authorize

                    bound = journal.execution.sets[self.run_id]
                    authorize(journal.repo, tx, journal.project, bound["set_id"], action=True)
                    hashes = set(self.source_hashes)
                    if hashes and one(
                        tx,
                        "SELECT 1 FROM blob_access_revocations WHERE project_id=:p AND sha256=ANY(:hashes)",
                        p=journal.project,
                        hashes=sorted(hashes),
                    ):
                        raise AccessDenied()
                    yield tx, hashes
                    return
                roots = [self.reference, *self.admission_references]
                hashes = self.source_hashes | authorized_source_hashes(
                    journal.repo, tx, journal.project, roots
                )
                if hashes and one(
                    tx,
                    "SELECT 1 FROM blob_access_revocations WHERE project_id=:p AND sha256=ANY(:hashes)",
                    p=journal.project,
                    hashes=sorted(hashes),
                ):
                    raise AccessDenied()
                yield tx, hashes
