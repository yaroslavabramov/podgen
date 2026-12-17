"""Session-scoped exclusion across I/O. Never return an uncertain lock to the pool."""

from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from threading import get_ident

from .database import query

_CURRENT = ContextVar("operation_locks", default=None)


@contextmanager
def operation_locks(database, *, hosted=False):
    """Procrastinate serializes hosted work. Local workers can race the CLI."""
    session = (
        nullcontext() if hosted else database.engine.connect().execution_options(isolation_level="AUTOCOMMIT")
    )
    with session as connection:
        token = _CURRENT.set((database, get_ident(), connection, set()))
        try:
            yield
            if connection is not None and connection.invalidated:
                raise RuntimeError("session_lock_lost")
        finally:
            _CURRENT.reset(token)


@contextmanager
def _session(database):
    scope = _CURRENT.get()
    if scope and scope[0] is database and scope[1] == get_ident():
        _, _, connection, held = scope
        if connection is not None and (connection.invalidated or connection.closed):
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
        # Sibling downloads inside one invocation can still overlap.
        if not active.isdisjoint(keys):
            raise busy if busy is not None else RuntimeError("session_lock_reentry")
        if connection is None:
            active.update(keys)
            try:
                yield
            finally:
                active.difference_update(keys)
            return
        if authorize:
            authorize(connection)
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
