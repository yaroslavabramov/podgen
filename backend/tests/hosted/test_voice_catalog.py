"""A tenant can hear released samples, never browse the publishing project's private recordings."""

import sys
from dataclasses import replace
from decimal import Decimal
from uuid import uuid4

import pytest
from starlette.requests import Request

from podgen import web_voice_samples_cli as cli
from podgen.domain.errors import AccessDenied, Conflict
from podgen.persistence.database import one, query
from podgen.web import playback
from podgen.web.casting import catalog
from podgen.web.casting.samples import VoiceSamples
from podgen.web.casting.voices import VoiceLibrary
from podgen.web.identity.memberships import MemberChange, change
from podgen.web.store import WebStore
from podgen.web_voice_samples_cli import provision
from tests.episode_production_support import Speech

from .support import sign_in, workspace


def test_only_an_explicit_release_is_playable_across_workspaces(repo, scope, operator, monkeypatch):
    database, objects = repo.database, repo.objects
    raw = operator.config.model_dump(mode="json")
    raw["settings"]["audio_profile"]["synthesis"].update(provider="gemini", model_id="gemini-3.8-flash-tts")
    operator = replace(operator, config=type(operator.config).model_validate(raw))
    publisher = WebStore(repo, scope[0])
    samples = VoiceSamples(publisher)
    identity = "release-" + uuid4().hex
    speech = Speech()

    class Voices:
        def list(self, *args, **kwargs):
            return dict(items=[dict(id=identity, name="Example speaker")], next_cursor=None)

    def publish():
        return provision(
            samples,
            [operator],
            Voices(),
            max_cost_usd=Decimal("1"),
            transport_factory=lambda: speech,
            publish_catalog=True,
        )

    with pytest.raises(AccessDenied):
        publish()
    assert not speech.calls
    with database.transaction() as tx:
        query(tx, "UPDATE project_members SET role='operator' WHERE project_id=:p", p=scope[0])
    key = samples.ensure(operator, identity, speech)["sample_key"]
    assert len(speech.calls) == 1
    tenant = workspace(database, objects, sign_in(database))
    listener = VoiceSamples(tenant)
    with pytest.raises(Conflict, match="voice_sample_not_prepared"):
        listener.source(operator, identity)

    assert publish()["published"] == [dict(voice_id=identity, sample_key=key)]
    assert publish()["reused"] == 1 and len(speech.calls) == 1
    monkeypatch.delenv(operator.config.settings.audio_profile.credential_env)
    library = VoiceLibrary(authorize=tenant.check_access, hosted=True, store=tenant)
    monkeypatch.setattr(library, "_get", lambda *_: pytest.fail("hosted HTTP cannot contact the provider"))
    result = library.list(operator, search=identity)
    [voice] = listener.attach(operator, result["items"])
    assert voice["name"] == "Example speaker" and voice["has_sample"]
    assert voice["sample_url"] == f"/api/workspaces/{tenant.project}/voices/{identity}/sample?preset=test"
    assert library.get(operator, identity)["id"] == identity
    request = Request({"type": "http", "method": "GET", "headers": [(b"range", b"bytes=0-9")]})
    response = playback.sample(request, tenant, listener, operator, identity)
    assert response.status_code == 206
    response.chunks.close()
    with database.read_transaction() as tx:
        assert not one(tx, "SELECT 1 FROM web_voice_samples WHERE project_id=:p", p=tenant.project)
        assert not one(tx, "SELECT 1 FROM blobs WHERE project_id=:p", p=tenant.project)

    guest_secret = sign_in(database)
    guest = workspace(database, objects, guest_secret)
    change(tenant, guest.initiator_id, MemberChange(expected_revision=0, role="viewer"))
    viewer = workspace(database, objects, guest_secret, tenant.project)
    prior = VoiceSamples(viewer).source(operator, identity)
    prior.authorize()
    change(tenant, guest.initiator_id, MemberChange(expected_revision=1, role=None))
    with pytest.raises(AccessDenied):
        prior.authorize()

    source = listener.source(operator, identity)
    with pytest.raises(AccessDenied):
        listener.ensure(operator, identity, speech)
    with pytest.raises(AccessDenied):
        catalog.revoke(tenant, key)
    with pytest.raises(AccessDenied):
        catalog.publish(WebStore(tenant.repo, tenant.project), {})
    config = cli.WebConfig(
        database.engine.url, publisher.project, repo.actor_id, objects.root, {operator.id: operator}
    )
    monkeypatch.setattr(cli.WebConfig, "load", lambda *args, **kwargs: config)
    monkeypatch.setattr(cli, "open_store", lambda *_: pytest.fail("object storage unavailable"))
    monkeypatch.setattr(sys, "argv", ["samples", "--config", "operator.json", "--revoke", key])
    cli.main()
    catalog.revoke(publisher, key)
    with pytest.raises(AccessDenied):
        source.authorize()
    with pytest.raises(Conflict, match="voice_sample_not_prepared"):
        playback.sample(request, tenant, listener, operator, identity)
    assert library.list(operator, search=identity)["items"] == []
    repeated = publish()
    assert repeated["published"] == [] and repeated["withdrawn"] == [key]
    assert len(speech.calls) == 1


def test_operator_cannot_publish_local_paths_to_the_shared_catalog(repo, scope, monkeypatch, capsys):
    config = cli.WebConfig(repo.database.engine.url, scope[0], repo.actor_id, repo.objects.root, {})
    monkeypatch.setattr(cli.WebConfig, "load", lambda *args, **kwargs: config)
    monkeypatch.setattr(
        sys, "argv", ["samples", "--config", "operator.json", "--publish-catalog", "--max-cost-usd", "0"]
    )
    with pytest.raises(SystemExit):
        cli.main()
    assert "shared S3 bucket" in capsys.readouterr().err
