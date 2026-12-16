from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from podgen.web.app import create_app
from podgen.web.config import Preset, WebConfig
from tests.episode_production_support import setup_episode


@pytest.fixture
def web(repo, scope, producer, monkeypatch):
    production, *_ = setup_episode(repo, scope, producer, monkeypatch)
    preset = Preset("local", "Test production profile", production)
    config = WebConfig("unused", scope[0], repo.actor_id, Path(repo.objects.root), {preset.id: preset}, True)
    app = create_app(config, repository=repo, available=lambda *a, **kw: True)
    with TestClient(app) as client:
        session = client.get("/api/session").json()
        client.headers["X-Podgen-CSRF"] = session["csrf_token"]
        yield client, app.state.store, config, production


@pytest.fixture
def show_body(web):
    preset = web[2].presets["local"]
    return dict(
        name="Decoded",
        description="Stories behind discoveries.",
        audience="Curious adults.",
        minutes=30,
        color=0,
        preset_id=preset.id,
        preset_hash=preset.fingerprint,
    )
