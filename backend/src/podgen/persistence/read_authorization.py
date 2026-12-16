"""Successful-node memoization for one read-only, repeatable-read authorization snapshot."""

from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import wraps

from .publication_scope import AccessChange, changed


@dataclass
class ReadAuthorization:
    transaction: object
    actor: object
    purpose: str
    completed: dict = field(default_factory=dict)
    write_projects: set = field(default_factory=set)
    owner: object | None = None


_SNAPSHOTS = ContextVar("podgen_fixed_authorization_snapshots", default=())


@contextmanager
def authorized_read(repo, transaction):
    from .publication_scope import owner_for

    publication = owner_for(transaction)
    if publication is not None:
        publication.sync()
    existing = repo._read_authorization.get()
    if (
        existing is not None
        and existing.transaction is transaction
        and existing.actor == repo.actor_id
        and existing.purpose == repo.purpose
    ):
        # A nested pre-publication check shares this exact local snapshot.
        # Publication clears its facts before classification can change access.
        yield
        return
    state = ReadAuthorization(transaction, repo.actor_id, repo.purpose)
    if publication is not None:
        publication.states.append((state, repo))
    token = repo._read_authorization.set(state)
    active = _SNAPSHOTS.set((*_SNAPSHOTS.get(), state))
    try:
        yield
    finally:
        if publication is not None:
            publication.states[:] = [(s, r) for s, r in publication.states if s is not state]
        _SNAPSHOTS.reset(active)
        repo._read_authorization.reset(token)


def authorization_state(repo, transaction=None):
    """Scope guard, including fast paths which read completed directly."""
    from .publication_scope import owner_for

    state = repo._read_authorization.get()
    tx = transaction if transaction is not None else state.transaction if state is not None else None
    publication = owner_for(tx)
    if publication is not None:
        publication.sync()
    return state


def notify(tx, effect):
    if not changed(tx, effect):
        invalidate_transaction(tx)


def access_mutation(method):
    @wraps(method)
    def mutate(tx, *args, **kwargs):
        try:
            return method(tx, *args, **kwargs)
        finally:
            notify(tx, AccessChange())

    return mutate


def invalidate_publication_facts(repo, transaction, *, effect=None):
    """Only a publication scope can prove which facts survive a mutation."""

    if changed(transaction, effect):
        return
    invalidate_transaction(transaction, current=authorization_state(repo, transaction))


def invalidate_transaction(transaction, *, current=None):
    states = [s for s in _SNAPSHOTS.get() if s.transaction is transaction]
    states.extend(
        state for op in _OPERATIONS.get() for state in op.states if state.transaction is transaction
    )
    if current is not None and current.transaction is transaction and all(s is not current for s in states):
        states.append(current)
    for state in states:
        facts = state.completed.get(("access_facts",))
        if facts is not None:
            facts.reset()
        state.completed.clear()
        state.write_projects.clear()


def checked_node(repo, transaction, key, load):
    state = authorization_state(repo, transaction)
    if (
        state is None
        or state.transaction is not transaction
        or state.actor != repo.actor_id
        or state.purpose != repo.purpose
    ):
        return load()
    if key not in state.completed:
        # Only complete authorization enters the memo. The separate active-path guard catches cycles.
        state.completed[key] = load()
    return state.completed[key]


_OPERATIONS = ContextVar("podgen_read_operations", default=())


class ReadOperation:
    """Own local snapshots, releasing every snapshot before remote object I/O."""

    def __init__(self, repo, *others, lock=None):
        self.repo = repo
        self.lock = lock
        self.states = [ReadAuthorization(None, r.actor_id, r.purpose, owner=self) for r in (repo, *others)]
        self.roles = {}
        self.transaction = None
        self.resources = ExitStack()
        self.borrowers = 0
        self.stale = False

    def connection(self):
        if self.transaction is None:
            db = self.repo.database
            self.transaction = self.resources.enter_context(
                db.read_transaction() if self.lock is None else db.transaction()
            )
            for state in self.states:
                state.transaction = self.transaction
            if self.lock is not None:
                try:
                    self.lock(self.transaction)
                except BaseException:
                    self.release()
                    raise
        return self.transaction

    def release(self):
        if self.borrowers:
            raise RuntimeError("object_io_inside_metadata_phase")
        try:
            self.resources.close()
        finally:
            self.transaction = None
            self.roles.clear()
            for state in self.states:
                state.transaction = None
                state.completed.clear()
                state.write_projects.clear()
            self.stale = False


def before_publication(repo):
    """An outer read must not resume with a snapshot predating our write."""
    for operation in _OPERATIONS.get():
        if operation.repo.database is repo.database and operation.transaction is not None:
            if operation.borrowers:
                # An active traversal must finish on one coherent snapshot.
                operation.stale = True
            else:
                operation.release()


@contextmanager
def read_operation(repo, *others, lock=None, fresh=False):
    """A bounded operation exposes repository values, never a SQL connection.

    Its SQL and remote object phases are disjoint. No caller can retain a public
    transaction handle while remote I/O releases the metadata snapshot.
    Use fresh=True for a new snapshot at a public or external boundary.
    A locked read owns a separate READ COMMITTED transaction. It must acquire
    and check its own locks afresh on each connection, including after object I/O.
    """
    # Explicit participants share only the SQL snapshot. Each purpose
    # has independent authorization facts. Storage waits clear them all.
    if others and (lock is not None or any(r.database is not repo.database for r in others)):
        raise ValueError("shared_read_requires_one_read_only_database")
    state = repo._read_authorization.get()
    if (
        not others
        and not fresh
        and lock is None
        and state is not None
        and state.actor == repo.actor_id
        and state.purpose == repo.purpose
    ):
        yield
        return
    operation = ReadOperation(repo, *others, lock=lock)
    tokens = [
        r._read_authorization.set(state) for r, state in zip((repo, *others), operation.states, strict=True)
    ]
    active = _OPERATIONS.set((*_OPERATIONS.get(), operation))
    try:
        yield
    finally:
        try:
            operation.release()
        finally:
            _OPERATIONS.reset(active)
            for token in reversed(tokens):
                token.var.reset(token)


@contextmanager
def read_connection(repo):
    """Borrow a SQL connection for a bounded read. Release it before storage or network I/O."""
    with read_operation(repo):
        state = repo._read_authorization.get()
        if state.owner is None:
            yield state.transaction
            return
        tx = state.owner.connection()
        state.owner.borrowers += 1
        try:
            yield tx
        finally:
            state.owner.borrowers -= 1
            if state.owner.stale and not state.owner.borrowers:
                state.owner.release()


@contextmanager
def object_io(repo):
    """Remote storage cannot keep an authorization transaction open while waiting.

    Local projections may reuse the current snapshot. For remote storage, callers
    reauthorize on return; releasing the snapshot also clears all completed nodes.
    """
    from .objects import FileObjectStore

    if not isinstance(repo.objects, FileObjectStore):
        state = repo._read_authorization.get()
        if _SNAPSHOTS.get() or state is not None and state.owner is None:
            raise RuntimeError("remote_storage_inside_unowned_read_snapshot")
        for operation in _OPERATIONS.get():
            operation.release()
    yield


def require_external_boundary():
    if _OPERATIONS.get() or _SNAPSHOTS.get():
        raise RuntimeError("provider_call_inside_read_operation")
