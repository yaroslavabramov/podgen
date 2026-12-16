"""Run a migration chain in a disposable database on the configured test server."""

import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text

from podgen.persistence.database import Database


@pytest.fixture
def migration_database(database):
    if os.environ.get("PODGEN_TEST_MIGRATIONS") != "1":
        pytest.skip("Set PODGEN_TEST_MIGRATIONS=1 for real CREATE DATABASE migration round-trip")
    name = "podgen_migration_" + uuid4().hex
    admin = create_engine(database.engine.url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    url = database.engine.url.set(database=name).render_as_string(hide_password=False)
    db = Database(url)

    def migrate(revision, *, downgrade=False):
        subprocess.run(
            [sys.executable, "-m", "alembic", "downgrade" if downgrade else "upgrade", revision],
            env=os.environ | {"PODGEN_DATABASE_URL": url},
            cwd=Path(__file__).resolve().parents[2],
            check=True,
        )

    try:
        with admin.connect() as connection:
            connection.execute(text(f"CREATE DATABASE {name}"))
        try:
            yield db, migrate
        finally:
            db.engine.dispose()
            with admin.connect() as connection:
                connection.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
    finally:
        admin.dispose()
