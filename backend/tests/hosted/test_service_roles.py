"""Exercise packaged database grants on a migrated disposable database."""

from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy.exc import ProgrammingError

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.persistence.database import one, query
from podgen.persistence.private_journal.writer import commit
from podgen.platform_setup_cli import install
from podgen.web.bundles import Installer
from podgen.web.funding import control
from podgen.web.identity import access, memberships, sessions
from tests.support.migrations import migration_database as migration_database
from tests.support.private_journal_core import prepare_private

from .support import sign_in, workspace


def _denied(tx, statement):
    with pytest.raises(ProgrammingError) as error, tx.begin_nested():
        tx.exec_driver_sql(statement)
    assert error.value.orig.sqlstate == "42501"


@pytest.fixture
def restricted_roles(migration_database):
    database, migrate = migration_database
    migrate("head")
    grants = (Path(__file__).parents[2] / "deploy/privileges.sql").read_text()
    # Create and use unique cluster roles inside a transaction that always rolls back.
    grants = grants.split("BEGIN;", 1)[1].rsplit("COMMIT;", 1)[0]
    suffix = uuid4().hex
    with database.engine.connect() as tx:
        if not tx.exec_driver_sql(
            "SELECT rolcreaterole OR rolsuper FROM pg_roles WHERE rolname=current_user"
        ).scalar():
            pytest.skip("Disposable role test requires CREATEROLE")
        for role in ("podgen_api", "podgen_worker", "podgen_operator"):
            name = f"{role}_{suffix}"
            tx.exec_driver_sql(f"CREATE ROLE {name} NOLOGIN")
            tx.exec_driver_sql(f"GRANT {name} TO CURRENT_USER")
            grants = grants.replace(role, name)
        tx.exec_driver_sql(grants)
        tx.exec_driver_sql(grants)

        def assume(role):
            tx.exec_driver_sql("RESET ROLE")
            tx.exec_driver_sql(f"SET LOCAL ROLE podgen_{role}_{suffix}")

        scope = SimpleNamespace(
            transaction=lambda: nullcontext(tx),
            read_transaction=lambda: nullcontext(tx),
            snapshot_transaction=lambda **kw: nullcontext(tx),
        )
        yield tx, scope, assume


def test_service_credentials_at_real_access_boundaries(restricted_roles, bundle):
    tx, db, assume = restricted_roles
    assume("api")
    secret = sign_in(db, provision=Installer(db, None, bundle, bundle.fingerprint))
    owner = workspace(db, None, secret)
    owner.authorize(tx, manage=True, spend=True)
    control.require_enabled(tx, lock=True)
    _denied(tx, "UPDATE web_accounts SET suspended_at=now()")
    _denied(tx, "UPDATE web_spend_control SET enabled=false")
    _denied(tx, "DELETE FROM web_credit_entries")
    _denied(tx, "INSERT INTO web_provider_dispatches DEFAULT VALUES")

    assume("worker")
    access.authorize_job(
        tx,
        owner.project,
        owner.repo.actor_id,
        owner.initiator_id,
        "run",
        grant_revision=owner.grant_revision,
        lock=True,
    )
    control.require_enabled(tx, lock=True)
    _denied(tx, "SELECT token_hash FROM web_sessions")
    _denied(tx, "SELECT subject FROM web_accounts")
    _denied(tx, "UPDATE web_memberships SET can_spend=true")
    _denied(tx, "UPDATE web_spend_control SET enabled=true")
    _denied(tx, "DELETE FROM web_provider_dispatches")

    assume("operator")
    assert sessions.purge_expired(db) == 0
    assert install(db, bundle, bundle.fingerprint) == 0
    bundle.presets[0].name = "Operator test"
    assert install(db, bundle, bundle.fingerprint) == 1
    audit = dict(operator="test", reason="role verification")
    assert memberships.suspend(db, owner.initiator_id, suspended=True, **audit)
    assert not control.change(tx, enabled=False, expected_revision=0, **audit)["enabled"]
    _denied(tx, "INSERT INTO web_sessions DEFAULT VALUES")
    _denied(tx, "DELETE FROM web_security_events")
    for table in ("web_commands", "web_auditions"):
        tx.exec_driver_sql(f"SELECT status FROM {table} FOR UPDATE")
        _denied(tx, f"UPDATE {table} SET status='queued'")
        _denied(tx, f"UPDATE {table} SET claim_token=NULL")


def test_api_rebuilds_stale_dependencies_but_cannot_change_the_inputs(restricted_roles):
    tx, db, assume = restricted_roles
    assume("api")
    owner = workspace(db, None, sign_in(db))
    repo, project = owner.repo, owner.project
    assume("worker")
    command = prepare_private(repo, project)
    commit(repo, project, command)
    result = RuntimeRef(record_kind="tool_execution", record_id=uuid4())
    repo.append_runtime(project, result, {"result": "ok"}, audience="evaluator")
    query(
        tx,
        """INSERT INTO semantic_execution_links(project_id,runtime_record_id,entry_id)
                VALUES(:p,:r,:e)""",
        p=project,
        r=result.record_id,
        e=command.entry_id,
    )
    # A legacy expansion has no trustworthy dependency version. Playback is the first reader.
    tx.exec_driver_sql("UPDATE execution_input_expansions SET owner_versions='{}'")
    assume("api")
    assert repo.get_runtime(project, result) == {"result": "ok"}
    assert str(project) in one(tx, "SELECT owner_versions FROM execution_input_expansions")["owner_versions"]
    _denied(tx, "UPDATE execution_input_sets SET roots='[]'")
    _denied(tx, "INSERT INTO execution_entries DEFAULT VALUES")
    _denied(tx, "DELETE FROM execution_record_withdrawals")
    tx.exec_driver_sql("RESET ROLE")
    query(
        tx,
        """INSERT INTO execution_record_withdrawals
             SELECT project_id,identity::uuid,:event,'withdrawn' FROM execution_input_resources
             WHERE resource_kind='runtime'""",
        event=uuid4(),
    )
    assume("api")
    with pytest.raises(AccessDenied):
        repo.get_runtime(project, result)
