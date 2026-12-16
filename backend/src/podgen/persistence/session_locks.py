"""Session-scoped exclusion across I/O. Never return an uncertain lock to the pool."""

from contextlib import contextmanager

from .database import query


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
    with database.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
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
            yield connection
        finally:
            release(connection, held)
