"""Session-scoped exclusion across I/O. Never return an uncertain lock to the pool."""

from contextlib import contextmanager
from contextvars import ContextVar
from threading import get_ident

from .database import query

_CURRENT = ContextVar("operation_locks", default=None)


@contextmanager
def operation_locks(database):
    """One session for the exclusion keys of a single worker invocation.

    Sibling downloads run on this same thread. Lock acquisition and release
    are synchronous, and no transaction or authorization crosses an await.
    """
    with database.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        token = _CURRENT.set((database, get_ident(), connection, set()))
        try:
            yield
            if connection.invalidated:
                raise RuntimeError("session_lock_lost")
        finally:
            _CURRENT.reset(token)


@contextmanager
def _session(database):
    scope = _CURRENT.get()
    if scope and scope[0] is database and scope[1] == get_ident():
        _, _, connection, held = scope
        if connection.invalidated or connection.closed:
            raise RuntimeError("session_lock_lost")
        yield connection, held
    else:
        with database.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            yield connection, set()


def release(connection, keys):
    if not keys or connection.invalidated:
        return
    try:
        result = query(
            connection,
            """SELECT pg_advisory_unlock(hashtextextended(k,0))
               FROM unnest(CAST(:keys AS text[])) AS v(k)""",
            keys=keys,
        )
        if not all(result.scalars()):
            raise RuntimeError("session_lock_lost")
    except BaseException:
        connection.invalidate()
        raise


@contextmanager
def session_locks(database, keys, *, busy, authorize=None):
    """Try a bounded set once. Callers that supply no busy error wait for ownership."""
    with _session(database) as (connection, active):
        if authorize:
            authorize(connection)
        # PostgreSQL lets a session reacquire its own keys. Two concurrent
        # downloads of the same operation must still conflict.
        if not active.isdisjoint(keys):
            raise busy if busy is not None else RuntimeError("session_lock_reentry")
        lock = "pg_advisory_lock" if busy is None else "pg_try_advisory_lock"
        try:
            rows = query(
                connection,
                f"""
                SELECT k,{lock}(hashtextextended(k,0)) AS held
                FROM unnest(CAST(:keys AS text[])) AS v(k)""",
                keys=list(keys),
            ).mappings()
            held = [r["k"] for r in rows if busy is None or r["held"]]
        except BaseException:
            connection.invalidate()
            raise
        try:
            if len(held) != len(keys):
                raise busy
            active.update(held)
            yield connection
        finally:
            active.difference_update(held)
            release(connection, held)
