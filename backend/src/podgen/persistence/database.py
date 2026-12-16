import json
from contextlib import contextmanager
from functools import lru_cache
from select import POLLIN, poll
from time import monotonic

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DisconnectionError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.pool import QueuePool


def _check_connections(engine):
    """Ping after a gap or a socket notification. Let SQLAlchemy replace dead sessions."""
    dialect = engine.dialect

    @event.listens_for(engine, "checkout")
    def check(connection, record, proxy):
        now = monotonic()
        last = record.info.get("checkout")
        record.info["checkout"] = now
        if last is None:
            return  # A newly established connection already has a server handshake.
        if connection.closed:
            raise DisconnectionError()
        if now - last < 1:
            # A failed socket is readable even with no query in flight.
            sockets = poll()
            sockets.register(connection, POLLIN)
            if not sockets.poll(0):
                return
        try:
            if not dialect.do_ping(connection):
                raise DisconnectionError()
        except dialect.dbapi.Error as exc:
            if not dialect.is_disconnect(exc, connection, None):
                raise
            raise DisconnectionError() from exc


class _ServicePool(QueuePool):
    """Observe only exhausted checkouts, including direct session leases."""

    on_timeout = None

    def connect(self):
        try:
            return super().connect()
        except PoolTimeout:
            if observer := self.on_timeout:
                observer()
            raise


def json_text(value):
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json", by_alias=True)
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


class Database:
    def __init__(self, url: str, **engine_options):
        self.engine = create_engine(url, **engine_options)
        _check_connections(self.engine)
        self.connection_limit = None
        self.service = None

    @classmethod
    def for_service(cls, url: str, service: str, *, connections: int, retained_connections: int = 5):
        """Open lazily up to the service limit and release burst capacity on check-in."""
        if service not in ("api", "worker") or not 1 <= connections <= 66 or retained_connections < 1:
            raise ValueError("invalid_service_pool")
        retained = min(connections, retained_connections)
        # Bound every service transaction, including settlement and native
        # journal writes. Use startup options so a checkout requires no SET.
        # Admission and recovery use shorter transaction-local limits.
        url = make_url(url)
        statement_limit = "20s" if service == "api" else "90s"
        options = " ".join(
            (
                *url.normalized_query.get("options", ()),
                "-c lock_timeout=2s",
                f"-c statement_timeout={statement_limit}",
            )
        )
        db = cls(
            url,
            poolclass=_ServicePool,
            pool_size=retained,
            max_overflow=connections - retained,
            pool_timeout=2,
            hide_parameters=True,
            connect_args=dict(application_name="podgen-" + service, connect_timeout=5, options=options),
        )
        db.connection_limit = connections
        db.service = service
        return db

    def observe_pool_timeouts(self, observer):
        if isinstance(self.engine.pool, _ServicePool):
            self.engine.pool.on_timeout = observer

    def read_transaction(self):
        return self.snapshot_transaction(read_only=True)

    @contextmanager
    def snapshot_transaction(self, *, read_only=False):
        # Psycopg sends the modes in BEGIN, before the first query takes its snapshot.
        with self.engine.connect() as connection:
            connection.execution_options(isolation_level="REPEATABLE READ")
            driver = connection.connection.dbapi_connection
            dialect = connection.dialect
            if read_only:
                # Preserve None (inherit the server default) as well as an explicit mode.
                # SQLAlchemy's postgresql_readonly option always resets to False.
                previous = dialect.get_readonly(driver)
                dialect.set_readonly(driver, True)
            try:
                with connection.begin():
                    yield connection
            finally:
                if read_only and not connection.invalidated:
                    dialect.set_readonly(driver, previous)

    @contextmanager
    def transaction(self):
        with self.engine.begin() as connection:
            yield connection


def read_only(connection) -> bool:
    """Return the transaction mode selected by snapshot_transaction, without a SQL round trip."""
    return bool(connection.dialect.get_readonly(connection.connection.dbapi_connection))


# Share SQLAlchemy's parsed statement and cache key, never bound parameters,
# connection state or results. Dynamic batch shapes can evict older statements.
_statement = lru_cache(maxsize=256)(text)


def query(connection, sql, **params):
    return connection.execute(_statement(sql), params)


def one(connection, sql, **params):
    return query(connection, sql, **params).mappings().first()


def bounded_rows(connection, sql, identities, **params):
    """Read a caller-owned finite identity set in bounded SQL parameter batches."""
    identities = tuple(dict.fromkeys(identities))
    for offset in range(0, len(identities), 64):
        yield from query(connection, sql, ids=list(identities[offset : offset + 64]), **params).mappings()
