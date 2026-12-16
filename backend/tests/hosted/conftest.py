import pytest

from podgen.web.bundles import export
from podgen.web.config import Preset
from tests.episode_production_support import setup_episode

from .oidc_support import Issuer


@pytest.fixture
def issuer():
    return Issuer()


@pytest.fixture
def operator(repo, scope, producer, monkeypatch):
    config, *_ = setup_episode(repo, (scope[0], None), producer, monkeypatch)
    return Preset("test", "Science", config)


@pytest.fixture
def bundle(repo, scope, operator):
    return export(repo, scope[0], {operator.id: operator})
