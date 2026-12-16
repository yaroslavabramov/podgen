"""Credential boundaries for the shipped deployment, without contacting any service."""

import json
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
import yaml
from pydantic import ValidationError

from podgen.domain.errors import ContractError
from podgen.web.config import WebConfig
from podgen.web_worker_cli import build_worker, worker_database

from .funding_support import policy

BACKEND = Path(__file__).resolve().parents[2]


def test_browser_schema_exports_offline_from_the_same_routes_as_the_hosted_api(platform, tmp_path):
    exported = subprocess.run(
        [sys.executable, "-B", "-m", "podgen.web_cli", "--hosted-openapi"],
        cwd=tmp_path,
        env={"PYTHONPATH": str(BACKEND / "src")},
        capture_output=True,
        check=True,
        timeout=30,
    )
    assert json.loads(exported.stdout) == platform.openapi()


def test_compose_keeps_browser_identity_out_of_generation():
    compose = yaml.safe_load((BACKEND / "deploy/compose.yaml").read_text())
    services = compose["services"]
    api, worker = services["api"], services["worker"]

    def sources(service):
        return {item if isinstance(item, str) else item["source"] for item in service["secrets"]}

    assert sources(api) == {"api_db", "api_objects", "podgen.json", "presets.json", "oidc"}
    assert sources(worker) == {"worker_db", "worker_objects", "worker.json", "providers"}
    assert "--config /run/secrets/worker.json" in worker["command"]
    assert compose["secrets"]["worker.json"]["file"] == "${PODGEN_CONFIG_DIR}/worker.json"


def test_paid_worker_needs_only_shared_settings(tmp_path, monkeypatch, issuer):
    path = tmp_path / "worker.json"
    monkeypatch.delenv("PODGEN_DATABASE_URL_FILE", raising=False)
    monkeypatch.setenv("PODGEN_DATABASE_URL", "postgresql+psycopg:///unused")
    monkeypatch.delenv("PODGEN_OIDC_CLIENT_SECRET", raising=False)
    monkeypatch.delenv("PODGEN_OIDC_CLIENT_SECRET_FILE", raising=False)
    shared = dict(mode="hosted", objects={"bucket": "podgen-test"})
    path.write_text(json.dumps(shared))
    with pytest.raises(ContractError, match="funding_policy_required"):
        WebConfig.load(path, worker=True, enable_paid_actions=True)
    shared["funding"] = policy().model_dump()
    path.write_text(json.dumps(shared))
    with pytest.raises(ValidationError):
        WebConfig.load(path)
    config = WebConfig.load(path, worker=True, enable_paid_actions=True, enable_paid_previews=True)
    database = worker_database(config, command_slots=1, preview_slots=1)
    try:
        worker = build_worker(config, database, None, command_slots=1, preview_slots=1)
        assert worker.queue.paid and worker.queue.previews and worker.queue.funding.policy == policy()
    finally:
        database.engine.dispose()

    # The CLI still validates older complete installations and drops API-only settings.
    legacy = dict(shared, approved_subjects=["private-subject"])
    path.write_text(json.dumps(legacy))
    with pytest.raises(ValidationError):
        WebConfig.load(path, worker=True)
    legacy.update(provider=issuer.settings.model_dump(), presets_file="unmounted", bundle_hash="a" * 64)
    path.write_text(json.dumps(legacy))
    assert WebConfig.load(path, worker=True, enable_paid_actions=True, enable_paid_previews=True) == config
    assert not config.approved_subjects and config.provider is None and config.bundle is None


def test_operator_commands_redact_private_inputs_before_logging(tmp_path):
    def failed(module, *args, database_url):
        # Exercise the actual entry points with no inherited service credentials.
        result = subprocess.run(
            [sys.executable, "-B", "-m", "podgen." + module, *args],
            cwd=tmp_path,
            env={"PYTHONPATH": str(BACKEND / "src"), "PODGEN_DATABASE_URL": database_url},
            text=True,
            capture_output=True,
            timeout=30,
        )
        assert result.returncode == 1 and not result.stdout
        assert "private" not in result.stderr and "Traceback" not in result.stderr
        return result.stderr.strip()

    pack = tmp_path / "presets.json"
    pack.write_text(json.dumps({"internal": "private preset detail"}))
    message = failed(
        "platform_setup_cli",
        "install",
        "--pack",
        pack,
        "--bundle-hash",
        "0" * 64,
        database_url="postgresql+psycopg:///unused",
    )
    assert message == "Podgen platform setup failed (ValidationError)"
    message = failed(
        "treasury_cli",
        "balance",
        "--workspace",
        str(uuid4()),
        database_url="postgresql+psycopg://operator@localhost:private-port/unused",
    )
    assert message == "Podgen treasury failed (ValueError)"
    pack.write_text(json.dumps({"mode": "hosted", "internal": "private provider credential"}))
    message = failed(
        "web_voice_samples_cli",
        "--config",
        pack,
        "--max-cost-usd",
        "0",
        database_url="postgresql+psycopg:///unused",
    )
    assert message == "Podgen voice catalog failed (ValidationError)"
