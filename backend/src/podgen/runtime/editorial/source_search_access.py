"""Live source authorization and withdrawal serialization for project-local retrieval projections."""

from contextlib import contextmanager
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError

from podgen.domain.contracts.common import BlobRef, RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.persistence.access_facts import access_facts
from podgen.persistence.database import one, query
from podgen.persistence.read_authorization import authorized_read, read_connection, read_operation
from podgen.persistence.source_access import resolved_inputs
from podgen.retrieval import RetrievalUnavailable


def _acquire(repo):
    with read_connection(repo):
        pass


class IndexAccess:
    def __init__(self, journal, owner: UUID | RuntimeRef):
        from .contracts import run_manifest_ref

        self.journal = journal
        self.source_hashes = set()
        self.admission_references = []
        # Before writing, research can index a packet directly. Once writing
        # starts its manifest owns ranking pages and its admitted inputs own access.
        if isinstance(owner, UUID):
            self.run_id = owner
            self.reference = run_manifest_ref(owner)
        else:
            self.run_id = None
            self.reference = owner

    def transaction(self):
        return self._locked(self._authorize)

    @contextmanager
    def _locked(self, prepare):
        journal = self.journal
        with journal.repo.database.transaction() as tx, authorized_read(journal.repo, tx):
            self._lock(tx)
            yield tx, prepare(tx)

    @contextmanager
    def statement(self, ctes, params):
        """Run one projection operation after acquiring the withdrawal locks.

        Every read or mutation starts from `granted` and returns `outcome`.
        Always retrieve the decision, including on a miss or a lost cursor.
        Validation and any conflict read must finish before committing.
        """

        def load(tx):
            from podgen.persistence.execution.live import verify_decision
            from podgen.persistence.execution.text import source_decision

            if self.run_id is None:
                # Line research can prepare documents before writing starts.
                hashes = self._authorize(tx)
                sql = f"WITH granted AS (SELECT true),{ctes} SELECT * FROM outcome"
                return hashes, query(tx, sql, **params).mappings().all()
            journal = self.journal
            hashes = set(self.source_hashes)
            requests = [journal.execution.last_input[self.run_id]]
            permission, values = source_decision(journal.repo, journal.project, requests, hashes)
            sql = f"""WITH permission AS MATERIALIZED ({permission}),
                    granted AS MATERIALIZED (
                      SELECT true FROM permission WHERE allowed
                    ), {ctes}
                    SELECT d.*,data.* FROM permission d LEFT JOIN (
                      SELECT true AS present,items.* FROM outcome items
                    ) data ON true"""
            rows = query(tx, sql, **(params | values)).mappings().all()
            verify_decision(journal.repo, tx, journal.project, requests, rows[0])
            return hashes, rows if rows[0]["present"] else []

        try:
            with self._locked(load) as (tx, (hashes, rows)):
                yield tx, hashes, rows
        except SQLAlchemyError as error:
            raise RetrievalUnavailable("source_search_index_unavailable") from error

    def select(self, sql, params):
        ctes = f"outcome AS (SELECT items.* FROM granted CROSS JOIN ({sql}) items)"
        with self.statement(ctes, params) as (_, _, rows):
            return rows

    @contextmanager
    def read(self, texts=()):
        """A local read can share its locked decision with exact source bindings.

        A remote cache miss releases every lock. Re-entering the operation then
        repeats both the action check and the binding check in a fresh transaction.
        """
        from podgen.persistence.text_source import VerifiedText

        journal = self.journal
        bindings = [
            (text.reference, text.blob)
            for text in texts
            if isinstance(text, VerifiedText)
            and text.project == journal.project
            and text.repo is journal.repo
            and text.prepared == (journal.execution, self.run_id)
        ]

        def acquire(tx):
            self._lock(tx)
            self._authorize(tx, bindings)

        with read_operation(journal.repo, lock=acquire):
            _acquire(journal.repo)
            yield
            _acquire(journal.repo)

    def _lock(self, tx):
        journal = self.journal
        # Same ordering as immutable archive publication and supported content withdrawal.
        if journal.repo.in_workspace(journal.project):
            one(tx, "SELECT project_id FROM projects WHERE project_id=:p FOR SHARE", p=journal.project)
            journal.authorize(tx)
            return
        member = one(
            tx,
            """SELECT role FROM project_members
            WHERE project_id=(SELECT project_id FROM projects WHERE project_id=:p FOR SHARE)
              AND actor_id=:a FOR SHARE""",
            p=journal.project,
            a=journal.repo.actor_id,
        )
        facts = access_facts(journal.repo, tx)
        facts.roles[journal.project] = dict(member) if member is not None else None
        journal.authorize(tx)

    def _authorize(self, tx, bindings=()):
        journal = self.journal
        # Read live denials after acquiring both locks. READ COMMITTED then
        # includes any withdrawal that previously held the project.
        if self.run_id is not None:
            from podgen.persistence.execution.text import check_bindings

            hashes = set(self.source_hashes)
            bound = journal.execution.last_input[self.run_id]
            check_bindings(
                journal.repo,
                tx,
                journal.project,
                bound,
                bindings,
                source_hashes=hashes,
            )
            return hashes
        roots = [self.reference, *self.admission_references]
        hashes = self.source_hashes | {
            ref.sha256
            for owner, ref in resolved_inputs(journal.repo, tx, journal.project, roots)
            if owner == journal.project and isinstance(ref, BlobRef)
        }
        if hashes and one(
            tx,
            "SELECT 1 FROM blob_access_revocations WHERE project_id=:p AND sha256=ANY(:hashes)",
            p=journal.project,
            hashes=sorted(hashes),
        ):
            raise AccessDenied()
        return hashes
