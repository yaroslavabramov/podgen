"""Exercise packaged database grants on a migrated disposable database."""

from uuid import uuid4

import pytest
from sqlalchemy.exc import ProgrammingError

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.persistence.database import one, query
from podgen.persistence.private_journal.writer import commit
from podgen.persistence.repository import Repository
from podgen.platform_setup_cli import install
from podgen.web import editorial
from podgen.web.bundles import Installer
from podgen.web.funding import control
from podgen.web.identity import access, memberships, sessions
from tests.support.private_journal_core import prepare_private
from tests.support.reading_outcome import native
from tests.support.service_roles import migration_database as migration_database
from tests.support.service_roles import restricted_roles as restricted_roles

from .support import sign_in, workspace


def _denied(tx, statement):
    with pytest.raises(ProgrammingError) as error, tx.begin_nested():
        tx.exec_driver_sql(statement)
    assert error.value.orig.sqlstate == "42501"


def test_service_credentials_at_real_access_boundaries(restricted_roles, bundle):
    roles = restricted_roles
    secret = sign_in(roles.api, provision=Installer(roles.api, None, bundle, bundle.fingerprint))
    owner = workspace(roles.api, None, secret)
    with roles.api.transaction() as tx:
        owner.authorize(tx, manage=True, spend=True)
        control.require_enabled(tx, lock=True)
        _denied(tx, "UPDATE web_accounts SET suspended_at=now()")
        _denied(tx, "UPDATE web_spend_control SET enabled=false")
        _denied(tx, "DELETE FROM web_credit_entries")
        _denied(tx, "INSERT INTO web_provider_dispatches DEFAULT VALUES")

    with roles.worker.transaction() as tx:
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

    assert sessions.purge_expired(roles.operator) == 0
    assert install(roles.operator, bundle, bundle.fingerprint) == 0
    bundle.presets[0].name = "Operator test"
    assert install(roles.operator, bundle, bundle.fingerprint) == 1
    audit = dict(operator="test", reason="role verification")
    assert memberships.suspend(roles.operator, owner.initiator_id, suspended=True, **audit)
    with roles.operator.transaction() as tx:
        assert not control.change(tx, enabled=False, expected_revision=0, **audit)["enabled"]
        _denied(tx, "INSERT INTO web_sessions DEFAULT VALUES")
        _denied(tx, "DELETE FROM web_security_events")
        for table in ("web_commands", "web_auditions"):
            tx.exec_driver_sql(f"SELECT status FROM {table} FOR UPDATE")
            _denied(tx, f"UPDATE {table} SET status='queued'")
            _denied(tx, f"UPDATE {table} SET claim_token=NULL")


def test_api_rebuilds_stale_dependencies_but_cannot_change_the_inputs(restricted_roles):
    roles = restricted_roles
    owner = workspace(roles.api, None, sign_in(roles.api))
    project = owner.project
    worker = Repository(roles.worker, None, owner.repo.actor_id, purpose="evaluation")
    command = prepare_private(worker, project)
    commit(worker, project, command)
    result = RuntimeRef(record_kind="tool_execution", record_id=uuid4())
    worker.append_runtime(project, result, {"result": "ok"}, audience="evaluator")
    with roles.worker.transaction() as tx:
        query(
            tx,
            """INSERT INTO semantic_execution_links(project_id,runtime_record_id,entry_id)
                VALUES(:p,:r,:e)""",
            p=project,
            r=result.record_id,
            e=command.entry_id,
        )
        # A legacy expansion has no trustworthy dependency version. The API is its first reader.
        tx.exec_driver_sql("UPDATE execution_input_expansions SET owner_versions='{}'")
    assert owner.repo.get_runtime(project, result) == {"result": "ok"}
    with roles.api.transaction() as tx:
        assert (
            str(project) in one(tx, "SELECT owner_versions FROM execution_input_expansions")["owner_versions"]
        )
        _denied(tx, "UPDATE execution_input_sets SET roots='[]'")
        _denied(tx, "INSERT INTO execution_entries DEFAULT VALUES")
        _denied(tx, "DELETE FROM execution_record_withdrawals")
    with roles.owner.transaction() as tx:
        query(
            tx,
            """INSERT INTO execution_record_withdrawals
               SELECT project_id,identity::uuid,:event,'withdrawn' FROM execution_input_resources
               WHERE resource_kind='runtime'""",
            event=uuid4(),
        )
    with pytest.raises(AccessDenied):
        owner.repo.get_runtime(project, result)


def test_api_recovers_a_script_committed_just_before_validation(
    restricted_roles, repo, producer, monkeypatch
):
    roles = restricted_roles
    owner = workspace(roles.api, repo.objects, sign_in(roles.api))
    worker = Repository(roles.worker, repo.objects, owner.repo.actor_id, purpose="evaluation")
    _, run_id = native(worker, (owner.project, None), producer, monkeypatch, legacy=True)
    row = dict(progress=dict(writing_run_id=str(run_id)), configuration={})
    script = editorial.script(owner.repo, owner.project, row)
    assert script["checked"] and script["utterances"]
    assert editorial.script(owner.repo, owner.project, row) == script
    with roles.api.transaction() as tx:
        assert tx.exec_driver_sql("SELECT count(*) FROM writing_outcome_validations").scalar_one() == 1
        _denied(tx, "DELETE FROM writing_outcome_validations")
        _denied(tx, "INSERT INTO runtime_records DEFAULT VALUES")
