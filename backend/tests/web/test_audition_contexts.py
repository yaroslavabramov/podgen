"""Draft/show membership never changes paid content identity or exposes another draft."""

from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest

from podgen.domain.errors import AccessDenied
from podgen.persistence.database import query
from podgen.web.casting.compilation import default_cast
from podgen.web.casting.voices import VoiceLibrary


def test_prepare_attaches_only_to_requested_context_and_reuses_content(web, monkeypatch):
    client, _, config, _ = web
    monkeypatch.setattr(VoiceLibrary, "validate", lambda *args: None)

    # Exercise the real preparation through HTTP with the fixture voice catalog.
    first, second = uuid4(), uuid4()
    preset = config.presets["local"]
    body = dict(
        preset_id=preset.id,
        preset_hash=preset.fingerprint,
        audience="Curious adults",
        cast=default_cast(preset).model_dump(mode="json"),
    )
    one = client.post("/api/auditions/prepare", json=dict(body, context_id=str(first)))
    assert one.status_code == 200, one.text
    identity = one.json()["id"]
    assert client.get("/api/auditions", params=dict(context_id=str(second))).json()["items"] == []
    repeated = client.post("/api/auditions/prepare", json=dict(body, context_id=str(first)))
    assert repeated.json()["id"] == identity
    shared = client.post("/api/auditions/prepare", json=dict(body, context_id=str(second)))
    assert shared.json()["id"] == identity
    for context in [first, second]:
        rows = client.get("/api/auditions", params=dict(context_id=str(context))).json()["items"]
        assert [r["id"] for r in rows] == [identity]
    auditions = client.app.state.auditions
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda _: auditions.attach(first, UUID(identity)), range(2)))
    assert len(auditions.list(context_id=first)) == 1
    assert len(auditions.list()) == 1


def test_membership_pagination_is_scoped_and_foreign_actor_cannot_attach(web, repo):
    client, _, config, _ = web
    auditions = client.app.state.auditions
    first, second = uuid4(), uuid4()
    for index in range(25):
        identity = uuid4()
        auditions.insert(
            identity,
            str(identity),
            "hash",
            dict(preset_id="local"),
            dict(manifest_hash="hash", max_cost_usd="1"),
        )
        auditions.attach(first, identity)
        if index == 0:
            auditions.attach(second, identity)
    page = client.get("/api/auditions", params=dict(context_id=str(first))).json()
    tail = client.get("/api/auditions", params=dict(context_id=str(first), before=page["next_cursor"])).json()
    assert len(page["items"]) == 20 and len(tail["items"]) == 5
    assert not {r["id"] for r in page["items"]} & {r["id"] for r in tail["items"]}
    assert len(client.get("/api/auditions", params=dict(context_id=str(second))).json()["items"]) == 1
    foreign = uuid4()
    with repo.database.transaction() as tx:
        query(
            tx,
            """INSERT INTO web_auditions(project_id,actor_id,audition_id,fingerprint,settings_hash,request,prepared)
            VALUES(:p,:a,:id,'foreign','hash','{}','{}')""",
            p=auditions.project,
            a=uuid4(),
            id=foreign,
        )
    with pytest.raises(AccessDenied):
        auditions.attach(first, foreign)
