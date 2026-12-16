"""Live source authorization and withdrawal serialization for project-local retrieval projections."""

from contextlib import contextmanager

from sqlalchemy.exc import SQLAlchemyError

from podgen.domain.errors import AccessDenied
from podgen.persistence.access_facts import access_facts
from podgen.persistence.database import one, query
from podgen.persistence.execution.reads import current_inputs
from podgen.persistence.read_authorization import authorized_read, read_connection, read_operation
from podgen.persistence.source_access import authorized_source_hashes
from podgen.retrieval import RetrievalUnavailable


@current_inputs
def _acquire(repo):
    with read_connection(repo):
        pass


class IndexAccess:
    def __init__(self, journal, shared_input_ref):
        self.journal, self.reference = journal, shared_input_ref
        self.source_hashes = set()
        self.admission_references = []
        self.run_id = None

    def transaction(self):
        return self._locked(self._authorize)

    @contextmanager
    def _locked(self, prepare):
        from podgen.persistence.execution.inputs import refresh_stale
        from podgen.persistence.execution.live import StaleInputs

        journal = self.journal
        for attempt in range(3):
            yielded = False
            try:
                with journal.repo.database.transaction() as tx, authorized_read(journal.repo, tx):
                    self._lock(tx)
                    result = prepare(tx)
                    yielded = True
                    yield tx, result
                return
            except StaleInputs as stale:
                if yielded or attempt == 2:
                    raise
                refresh_stale(journal.repo, stale.project, stale.set_ids)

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
                # Older scopes resolve their root graph on this transaction.
                hashes = self._authorize(tx)
                sql = f"WITH granted AS (SELECT true),{ctes} SELECT * FROM outcome"
                return hashes, query(tx, sql, **params).mappings().all()
            journal = self.journal
            hashes = set(self.source_hashes)
            requests = [(journal.execution.sets[self.run_id]["set_id"], True)]
            permission, values = source_decision(journal.repo, journal.project, requests, hashes)
            sql = f"""WITH permission AS MATERIALIZED ({permission}),
                    granted AS MATERIALIZED (
                      SELECT true FROM permission WHERE allowed AND cardinality(stale_sets)=0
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
            bound = journal.execution.sets[self.run_id]
            check_bindings(
                journal.repo,
                tx,
                journal.project,
                bound["set_id"],
                bindings,
                action=True,
                source_hashes=hashes,
            )
            return hashes
        roots = [self.reference, *self.admission_references]
        hashes = self.source_hashes | authorized_source_hashes(journal.repo, tx, journal.project, roots)
        if hashes and one(
            tx,
            "SELECT 1 FROM blob_access_revocations WHERE project_id=:p AND sha256=ANY(:hashes)",
            p=journal.project,
            hashes=sorted(hashes),
        ):
            raise AccessDenied()
        return hashes
