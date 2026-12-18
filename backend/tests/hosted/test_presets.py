import json
from uuid import uuid4

import pytest
from pydantic import ValidationError

from podgen.domain.errors import ContractError
from podgen.domain.references import walk_values
from podgen.episodes.production.prepare import prepare, validate_configuration
from podgen.episodes.production.topic import assignment
from podgen.persistence.database import one
from podgen.web.bundles import Bundle, Installer, export
from podgen.web.config import WebConfig
from podgen.web.identity.access import resolve
from podgen.web.identity.sessions import fingerprint
from podgen.web.profiles import Preset, parse_presets
from podgen.web_setup_cli import preset_from_episode
from tests.episode_production_support import setup_episode

from .support import sign_in, workspace


def test_solo_measurement_survives_installation_without_source_access(repo, scope, producer, monkeypatch):
    project = scope[0]
    config, runner, *_ = setup_episode(repo, (project, None), producer, monkeypatch)
    prepare(repo, project, config)
    source = preset_from_episode(repo, project, runner.run())
    private = source.settings.duration_reference
    presets = {"solo": Preset("solo", "Studio", source)}
    pack = export(repo, project, presets)
    wire = pack.model_dump_json()
    for value in (
        private.assembly_ref.record_id,
        private.source_script_ref.record_id,
        private.source_script_hash,
    ):
        assert str(value) not in wire
    assert (
        "duration_reference"
        not in export(repo, project, presets, omit_duration_reference=True)
        .presets[0]
        .configuration["settings"]
    )
    installed = Bundle.model_validate_json(wire).check()
    db = repo.database
    secret = sign_in(db, provision=Installer(db, repo.objects, installed, installed.fingerprint))
    store = workspace(db, repo.objects, secret)
    with db.read_transaction() as tx:
        _, rows = resolve(tx, fingerprint(secret), store.project, bundle_hash=installed.fingerprint)
    target = parse_presets(rows)["solo"].config
    assert store.project != project
    row = prepare(store.repo, store.project, target)
    assert assignment(target, progress=row["progress"]).duration_estimate == private.estimate


def test_signup_installs_only_approved_settings_bound_to_one_project(repo, scope, operator, bundle):
    wire = bundle.model_dump_json()
    assert str(scope[0]) not in wire
    assert not list(walk_values(json.loads(wire)))
    config = operator.config
    assert config.topic not in wire and str(config.run_id) not in wire
    approved = Bundle.model_validate_json(wire).check()
    db = repo.database
    install = Installer(db, repo.objects, approved, approved.fingerprint)
    refs = []
    for _ in range(2):
        secret = sign_in(db, provision=install)
        store = workspace(db, repo.objects, secret)
        with db.transaction() as tx:
            assert not install(tx, store.project, store.repo.actor_id)
            _, presets = resolve(tx, fingerprint(secret), store.project, bundle_hash=approved.fingerprint)
            assert one(
                tx, "SELECT count(*) AS n FROM artifact_revisions WHERE project_id=:p", p=store.project
            )["n"] == len(approved.profiles)
            assert not one(tx, "SELECT 1 FROM runtime_records WHERE project_id=:p", p=store.project)
        compiled = parse_presets(presets)["test"].config
        validate_configuration(store.repo, store.project, compiled)
        refs.append({r for _, _, r in walk_values(compiled.model_dump(mode="json"))})
    assert refs[0] and refs[0].isdisjoint(refs[1])


def test_operator_pack_rejects_raw_references(bundle, operator):
    data = bundle.model_dump(mode="json")
    data["presets"][0]["configuration"]["settings"]["writer_profile_ref"] = (
        operator.config.settings.writer_profile_ref.model_dump(mode="json")
    )
    with pytest.raises(ContractError, match="raw_reference"):
        Bundle.model_validate(data).check()


def test_hosted_offer_requires_an_acceptance_path(bundle):
    del bundle.presets[0].configuration["settings"]["audio_verification"]
    with pytest.raises(ContractError, match="hosted_audio_verification_required"):
        bundle.check()


def test_hosted_pack_checks_native_audio_format_before_research(bundle):
    bundle.presets[0].configuration["settings"]["audio_profile"]["synthesis"]["sample_rate_hz"] = 123
    with pytest.raises(ContractError, match="unsupported_eleven_lossless_format"):
        bundle.check()


def test_separate_hosted_runtime_settings(issuer, monkeypatch, tmp_path, bundle):
    (tmp_path / "pack.json").write_text(bundle.model_dump_json())
    path = tmp_path / "hosted.json"
    raw = dict(
        mode="hosted",
        objects={"bucket": "podgen-test"},
        provider=issuer.settings.model_dump(),
        presets_file="pack.json",
        bundle_hash=bundle.fingerprint,
    )
    path.write_text(json.dumps(raw))
    for name in ("PODGEN_DATABASE_URL_FILE", "PODGEN_OIDC_CLIENT_SECRET_FILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PODGEN_DATABASE_URL", "postgresql+psycopg:///unused")
    monkeypatch.setenv("PODGEN_OIDC_CLIENT_SECRET", "secret-" + str(uuid4()))
    config = WebConfig.load(path)
    assert config.hosted and config.bundle == bundle
    assert not config.enable_paid_actions
    assert config.client_secret not in repr(config)
    with pytest.raises(ContractError, match="generation_limits_required"):
        WebConfig.load(path, enable_paid_actions=True)
    monkeypatch.delenv("PODGEN_OIDC_CLIENT_SECRET")
    with pytest.raises(ValidationError):
        WebConfig.load(path, worker=True)
    path.write_text(json.dumps(dict(raw, bundle_hash="0" * 64)))
    with pytest.raises(ContractError, match="workspace_bundle_mismatch"):
        WebConfig.load(path)


def test_operator_rollout_is_repeatable_and_preserves_existing_bindings(repo, bundle):
    from podgen.platform_setup_cli import install

    db = repo.database
    first = Installer(db, repo.objects, bundle, bundle.fingerprint)
    secret = sign_in(db, provision=first)
    store = workspace(db, repo.objects, secret)
    with db.read_transaction() as tx:
        _, before = resolve(tx, fingerprint(secret), store.project, bundle_hash=first.fingerprint)
    changed = bundle.model_copy(deep=True)
    changed.presets[0].name = "Revised"
    updated = Installer(db, repo.objects, changed, changed.fingerprint)
    with db.transaction() as tx:
        assert updated(tx, store.project, store.repo.actor_id)
        assert not updated(tx, store.project, store.repo.actor_id)
        _, after = resolve(tx, fingerprint(secret), store.project, bundle_hash=first.fingerprint)
        _, revised = resolve(tx, fingerprint(secret), store.project, bundle_hash=updated.fingerprint)
        assert before == after
        assert revised[0]["name"] == "Revised"
        assert before[0]["configuration"]["settings"] == revised[0]["configuration"]["settings"]
    with pytest.raises(ContractError, match="workspace_bundle_mismatch"):
        install(db, bundle, changed.fingerprint)
