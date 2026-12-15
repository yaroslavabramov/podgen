"""Transaction characteristics belong to one checkout, including on rollback."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from podgen.persistence.database import Database


def modes(tx):
    return tx.execute(
        text(
            "SELECT pg_backend_pid(), current_setting('transaction_isolation'), current_setting('transaction_read_only')"
        )
    ).one()


def test_snapshot_modes_and_pool_reuse(database):
    # An isolated pool lets us exercise the same physical session with both server defaults.
    db = Database(database.engine.url)
    try:
        with db.transaction() as tx:
            pid, ordinary, _ = modes(tx)
        with db.read_transaction() as tx:
            assert modes(tx) == (pid, "repeatable read", "on")
        with pytest.raises(DBAPIError) as denied, db.read_transaction() as tx:
            tx.execute(text("DELETE FROM projects WHERE false"))
        assert denied.value.orig.sqlstate == "25006"
        with db.snapshot_transaction() as tx:
            assert modes(tx) == (pid, "repeatable read", "off")
            tx.execute(text("DELETE FROM projects WHERE false"))
        with db.transaction() as tx:
            assert modes(tx) == (pid, ordinary, "off")
            tx.exec_driver_sql("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
        with db.read_transaction() as tx:
            assert modes(tx) == (pid, "repeatable read", "on")
        with db.transaction() as tx:
            assert modes(tx) == (pid, ordinary, "on")
        with db.snapshot_transaction() as tx:
            assert modes(tx) == (pid, "repeatable read", "on")
    finally:
        db.engine.dispose()
