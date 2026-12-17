"""Exercise packaged database grants on a migrated disposable database."""

import json
from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError, ProgrammingError

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.persistence.database import one, query
from podgen.persistence.private_journal.store import save
from podgen.persistence.repository import Repository
from podgen.platform_setup_cli import install, isolate_restore, main
from podgen.runtime.editorial.journal import WritingJournal
from podgen.web import control, editorial
from podgen.web.bundles import Installer
from podgen.web.casting import catalog
from podgen.web.casting.samples import VoiceSamples
from podgen.web.identity import access, memberships, sessions
from podgen.web.service.status import database_ready
from podgen.web.store import WebStore
from podgen.web_voice_samples_cli import provision
from tests.episode_production_support import Speech
from tests.support.private_journal_core import prepare_private
from tests.support.reading_outcome import native
from tests.support.service_roles import migration_database as migration_database
from tests.support.service_roles import restricted_roles as restricted_roles

from .support import sign_in, workspace


def _denied(tx, statement):
    with pytest.raises(ProgrammingError) as error, tx.begin_nested():
        tx.exec_driver_sql(statement)
    assert error.value.orig.sqlstate == "42501"


def test_readiness_requires_permissions_for_the_current_service(restricted_roles):
    roles = restricted_roles
    roles.worker.service = "worker"
    roles.api.service = "api"
    assert database_ready(roles.api) and database_ready(roles.worker)
    with roles.worker.read_transaction() as tx:
        name = tx.exec_driver_sql("SELECT current_user").scalar_one()
    with roles.owner.transaction() as tx:
        tx.exec_driver_sql(f"REVOKE INSERT ON procrastinate_workers FROM {name}")
    assert not database_ready(roles.worker)
    assert database_ready(roles.api)


def test_operator_cli_can_pin_the_closed_gate_before_enabling_workers(restricted_roles, monkeypatch, capsys):
    operator = restricted_roles.operator
    with operator.read_transaction() as tx:
        name = tx.exec_driver_sql("SELECT current_user").scalar_one()
    url = operator.engine.url.update_query_dict({"options": f"-crole={name}"})
    monkeypatch.delenv("PODGEN_DATABASE_URL_FILE", raising=False)
    monkeypatch.setenv("PODGEN_DATABASE_URL", url.render_as_string(hide_password=False))
    capsys.readouterr()

    def command(*args):
        main(args)
        return json.loads(capsys.readouterr().out)

    initial = command("spending-status")
    options = ["--operator", "release", "--reason", "Check pilot deployment", "--expected-revision"]
    paused = command("pause-spending", *options, str(initial["revision"]))
    assert paused == command("spending-status") == dict(enabled=False, revision=1)
    with pytest.raises(SystemExit, match="spending_control_changed"):
        command("resume-spending", *options, str(initial["revision"]))
    assert command("spending-status") == paused
    assert command("resume-spending", *options, str(paused["revision"])) == dict(enabled=True, revision=2)


def test_service_credentials_at_real_access_boundaries(restricted_roles, bundle):
    roles = restricted_roles
    secret = sign_in(roles.api, provision=Installer(roles.api, None, bundle, bundle.fingerprint))
    owner = workspace(roles.api, None, secret)
    with roles.api.transaction() as tx:
        owner.authorize(tx, manage=True)
        control.require_enabled(tx, lock=True)
        _denied(tx, "UPDATE web_accounts SET suspended_at=now()")
        _denied(tx, "UPDATE web_spend_control SET enabled=false")
        _denied(tx, "INSERT INTO procrastinate_workers DEFAULT VALUES")
        _denied(tx, "SELECT body FROM execution_objects")
        query(tx, "SELECT sha256 FROM execution_objects LIMIT 1")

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
        _denied(tx, "UPDATE web_memberships SET role='editor'")
        _denied(tx, "UPDATE web_spend_control SET enabled=true")
        _denied(tx, "DELETE FROM execution_entries")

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
            _denied(tx, f"SELECT status FROM {table} FOR UPDATE")
            _denied(tx, f"UPDATE {table} SET status='queued'")
            _denied(tx, f"UPDATE {table} SET delivery_id=NULL")


def test_isolated_restore_rejects_stale_commands_and_invalidates_only_old_credentials(restricted_roles):
    roles = restricted_roles
    subject = str(uuid4())
    secret = sign_in(roles.api, subject=subject)
    original = sessions.describe(roles.api, secret)
    state, browser = sessions.new_secret(), sessions.new_secret()
    issuer = bytes(32)
    sessions.start_attempt(roles.api, state, browser, issuer)
    name = roles.owner.engine.url.database
    audit = dict(operator="recovery", reason="isolated backup")

    def isolate(revision, target=name):
        return isolate_restore(roles.operator, database_name=target, expected_revision=revision, **audit)

    with pytest.raises(ContractError, match="restore_database_mismatch"):
        isolate(0, "another_database")
    # Fail at the final audit insert. Neither the pause nor either deletion may survive.
    with roles.owner.transaction() as tx:
        tx.exec_driver_sql(
            "ALTER TABLE web_security_events ADD CONSTRAINT block_restore "
            "CHECK (event_type <> 'restore_logins_invalidated')"
        )
    with pytest.raises(IntegrityError):
        isolate(0)
    assert sessions.describe(roles.api, secret) == original
    with roles.owner.transaction() as tx:
        assert control.current(tx) == dict(enabled=True, revision=0)
        tx.exec_driver_sql("ALTER TABLE web_security_events DROP CONSTRAINT block_restore")
    assert isolate(0) == dict(enabled=False, revision=1, sessions=1, attempts=1)
    with pytest.raises(access.LoginRequired):
        sessions.describe(roles.api, secret)
    with pytest.raises(access.LoginRequired):
        sessions.consume_attempt(roles.api, state, browser, issuer)

    # Even a backup taken while paused must fence a previously authorized reopen.
    assert isolate(1) == dict(enabled=False, revision=2, sessions=0, attempts=0)
    fresh = sign_in(roles.api, subject=subject)
    with pytest.raises(Conflict, match="spending_control_changed"):
        isolate(1)
    with roles.operator.transaction() as tx:
        with pytest.raises(Conflict, match="spending_control_changed"):
            control.change(tx, enabled=True, expected_revision=1, **audit)
        entry = one(
            tx,
            """SELECT details FROM web_security_events
                         WHERE event_type='restore_logins_invalidated' AND details->>'revision'='1'""",
        )
        assert entry["details"] == dict(reason=audit["reason"], revision=1, sessions=1, attempts=1)
    assert sessions.describe(roles.api, fresh)["workspaces"] == original["workspaces"]


def test_api_rebuilds_stale_dependencies_but_cannot_change_the_inputs(restricted_roles):
    roles = restricted_roles
    owner = workspace(roles.api, None, sign_in(roles.api))
    project = owner.project
    worker = Repository(roles.worker, None, owner.repo.actor_id, purpose="evaluation")
    command = prepare_private(worker, project)
    save(WritingJournal(worker, project), command)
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
        _denied(tx, "UPDATE execution_input_points SET series_id=gen_random_uuid()")
        _denied(tx, "DELETE FROM execution_series_resources")
        _denied(tx, "UPDATE execution_series_resources SET read_required=true")
        with pytest.raises(IntegrityError) as in_use, tx.begin_nested():
            tx.exec_driver_sql("DELETE FROM execution_input_points WHERE active")
        assert in_use.value.orig.sqlstate == "23503"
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


def test_api_can_read_but_never_certify_the_workers_script(restricted_roles, repo, producer, monkeypatch):
    roles = restricted_roles
    owner = workspace(roles.api, repo.objects, sign_in(roles.api))
    worker = Repository(roles.worker, repo.objects, owner.repo.actor_id, purpose="evaluation")
    _, run_id = native(worker, (owner.project, None), producer, monkeypatch)
    row = dict(progress=dict(writing_run_id=str(run_id)), configuration={})
    script = editorial.script(owner.repo, owner.project, row)
    assert script["checked"] and script["utterances"]
    assert editorial.script(owner.repo, owner.project, row) == script
    with roles.api.transaction() as tx:
        assert tx.exec_driver_sql("SELECT count(*) FROM writing_outcome_validations").scalar_one() == 1
        _denied(tx, "DELETE FROM writing_outcome_validations")
        _denied(tx, "INSERT INTO writing_outcome_validations DEFAULT VALUES")
        _denied(tx, "INSERT INTO runtime_records DEFAULT VALUES")


def test_catalog_can_prepare_release_and_withdraw_without_customer_credentials(
    restricted_roles, repo, operator
):
    roles = restricted_roles
    project, actor = uuid4(), uuid4()
    with roles.owner.transaction() as tx:
        query(tx, "INSERT INTO projects(project_id,namespace_kind) VALUES(:p,'tenant')", p=project)
        query(tx, "INSERT INTO project_members VALUES(:p,:a,'operator')", p=project, a=actor)
    publisher = WebStore(Repository(roles.catalog, repo.objects, actor, purpose="evaluation"), project)
    config = operator.config.model_dump(mode="json")
    config["settings"]["audio_profile"]["synthesis"].update(
        provider="gemini", model_id="gemini-3.8-flash-tts"
    )
    preset = replace(operator, config=type(operator.config).model_validate(config))
    voice = {"id": "catalog-test", "name": "Test"}
    voices = SimpleNamespace(list=lambda *args, **kw: dict(items=[voice], next_cursor=None))
    speech = Speech()
    batch = provision(
        VoiceSamples(publisher),
        [preset],
        voices,
        max_cost_usd=Decimal("1"),
        transport_factory=lambda: speech,
        publish_catalog=True,
    )
    assert len(speech.calls) == 1
    [published] = batch["published"]
    viewer = workspace(roles.api, repo.objects, sign_in(roles.api))
    source = VoiceSamples(viewer).source(preset, voice["id"])
    source.authorize()
    catalog.revoke(publisher, published["sample_key"])
    with pytest.raises(AccessDenied):
        source.authorize()
    with roles.catalog.transaction() as tx:
        _denied(tx, "SELECT subject FROM web_accounts")
        _denied(tx, "SELECT token_hash FROM web_sessions")
        _denied(tx, "UPDATE web_commands SET status='queued'")
    for db in (roles.worker, roles.api):
        with db.transaction() as tx:
            _denied(tx, "INSERT INTO web_voice_catalog DEFAULT VALUES")


def test_only_operator_can_retire_versions(restricted_roles):
    from podgen.persistence.object_cleanup import _retire

    roles, project = restricted_roles, uuid4()
    with roles.owner.transaction() as tx:
        query(tx, "INSERT INTO projects(project_id, namespace_kind) VALUES(:p,'tenant')", p=project)
    assert _retire(roles.operator, project, "key", "old")
    for role in (roles.worker, roles.api, roles.catalog):
        with role.transaction() as tx:
            assert (
                query(
                    tx, "SELECT version_id FROM retired_object_versions WHERE project_id=:p", p=project
                ).scalar_one()
                == "old"
            )
            _denied(tx, "INSERT INTO retired_object_versions SELECT * FROM retired_object_versions")
            _denied(tx, "DELETE FROM retired_object_versions")
