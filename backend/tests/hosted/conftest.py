import pytest

from podgen.web.bundles import export
from podgen.web.config import Preset
from tests.episode_production_support import setup_episode

from .generation_support import policy, verified
from .oidc_support import Issuer


@pytest.fixture
def issuer():
    return Issuer()


@pytest.fixture
def operator(repo, scope, producer, monkeypatch):
    config, *_ = setup_episode(repo, (scope[0], None), producer, monkeypatch)
    return Preset("test", "Science", verified(config, monkeypatch))


@pytest.fixture
def bundle(repo, scope, operator):
    return export(repo, scope[0], {operator.id: operator})


@pytest.fixture
def platform(repo, bundle, issuer, monkeypatch):
    from podgen.web import app
    from podgen.web.config import HostedConfig
    from podgen.web.storage import S3Storage

    settings = HostedConfig(
        database_url=repo.database.engine.url.render_as_string(hide_password=False),
        objects=S3Storage("podgen-test"),
        provider=issuer.settings,
        client_secret="test",
        bundle=bundle,
        bundle_hash=bundle.fingerprint,
        enable_paid_actions=True,
        enable_paid_previews=True,
        limits=policy(),
        registration="open",
    )
    monkeypatch.setattr(app, "open_store", lambda _: repo.objects)
    return app.create_app(
        settings, identity_transport=issuer.client._transport, available=lambda *a, **kw: True
    )
