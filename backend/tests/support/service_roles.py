"""Exercise real, independent PostgreSQL logins using the deployment grants."""

from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from podgen.persistence.database import Database

from .migrations import migration_database as migration_database


@pytest.fixture
def restricted_roles(migration_database):
    owner, migrate = migration_database
    migrate("head")
    grants = (Path(__file__).parents[2] / "deploy/privileges.sql").read_text()
    grants = grants.split("BEGIN;", 1)[1].rsplit("COMMIT;", 1)[0]
    suffix = uuid4().hex
    names = {role: f"podgen_{role}_{suffix}" for role in ("api", "worker", "operator", "catalog")}
    with owner.transaction() as tx:
        if not tx.exec_driver_sql(
            "SELECT rolcreaterole OR rolsuper FROM pg_roles WHERE rolname=current_user"
        ).scalar():
            pytest.skip("Disposable role test requires CREATEROLE")
        for role, name in names.items():
            tx.exec_driver_sql(f"CREATE ROLE {name} NOLOGIN")
            tx.exec_driver_sql(f"GRANT {name} TO CURRENT_USER")
            grants = grants.replace(f"podgen_{role}", name)
        tx.exec_driver_sql(grants)
        tx.exec_driver_sql(grants)
    try:
        with ExitStack() as stack:
            clients = {}
            for role, name in names.items():
                db = Database(owner.engine.url, connect_args={"options": f"-crole={name}"})
                stack.callback(db.engine.dispose)
                with db.read_transaction() as tx:
                    assert tx.exec_driver_sql("SELECT current_user").scalar_one() == name
                clients[role] = db
            yield SimpleNamespace(owner=owner, **clients)
    finally:
        # Only the generated NOLOGIN roles in this disposable database own grants.
        roles = ", ".join(names.values())
        with owner.transaction() as tx:
            tx.exec_driver_sql(f"DROP OWNED BY {roles}")
            tx.exec_driver_sql(f"DROP ROLE {roles}")
