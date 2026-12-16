"""Account for database health round trips outside SQLAlchemy cursor events."""

from contextlib import contextmanager
from time import perf_counter_ns
from unittest.mock import patch

from sqlalchemy import event


@contextmanager
def pool_traffic(engine, counters):
    """Wrap only the measured engine. The observer, fixtures and providers are excluded."""
    original = engine.dialect.do_ping

    def ping(connection):
        metrics = counters()
        started = perf_counter_ns()
        try:
            return original(connection)
        finally:
            metrics["pings"] += 1
            metrics["ping_ns"] += perf_counter_ns() - started

    def checkout(*_):
        counters()["checkouts"] += 1

    with patch.object(engine.dialect, "do_ping", ping):
        event.listen(engine, "checkout", checkout)
        try:
            yield
        finally:
            event.remove(engine, "checkout", checkout)
