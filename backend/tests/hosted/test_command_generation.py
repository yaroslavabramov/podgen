"""A delayed HTTP retry must never stop a colleague's newer work."""

from uuid import UUID, uuid4

import pytest

from .browser import client, create_show, episode_body, login, prefix
from .funding_support import credit


@pytest.fixture
def editors(platform, issuer, database):
    with client(platform) as owner:
        editor = client(platform)
        first = login(owner, issuer)
        second = login(editor, issuer)
        root = prefix(first)
        response = owner.put(
            root + "/members/" + second["account_id"],
            json=dict(role="editor", can_spend=True, expected_revision=0),
        )
        assert response.status_code == 200
        credit(database, UUID(first["workspaces"][0]["project_id"]), 100)
        try:
            yield owner, editor, root
        finally:
            editor.close()


def admit(browser, path, body, *, preview=False):
    quote = browser.post(path + "/quote", json=body)
    assert quote.status_code == 200, quote.text
    accepted = browser.post(
        path + ("/start" if preview else ""),
        json=body,
        headers={"X-Podgen-Quote": quote.json()["quote_hash"]},
    )
    assert accepted.status_code == 202, accepted.text
    return accepted.json()


def test_old_pause_cannot_cancel_new_resume(editors):
    owner, editor, root = editors
    body = episode_body(create_show(owner, root))
    base = root + "/episodes"
    episode = admit(owner, base + "/start", body)
    url = base + "/" + episode["run_id"]
    old = dict(expected_command_id=episode["command_id"])
    assert owner.post(url + "/pause").status_code == 422
    first = owner.post(url + "/pause", json=old)
    assert first.status_code == 200 and first.json()["command_status"] == "cancelled"
    assert owner.post(url + "/pause", json=old).json() == first.json()
    new = dict(command_id=str(uuid4()), operation="resume", expected_revision=first.json()["revision"])
    admit(editor, url + "/commands", new)
    for stale in (old, dict(expected_command_id=None)):
        assert owner.post(url + "/pause", json=stale).status_code == 409
    row = owner.get(url).json()
    assert row["command_status"] == "queued" and row["command_id"] == new["command_id"]
    assert owner.get(root + "/funding").json()["held_credits"] == 30
    assert editor.post(url + "/pause", json=dict(expected_command_id=new["command_id"])).status_code == 200
    assert owner.get(root + "/funding").json()["held_credits"] == 0


def test_old_preview_cancel_cannot_cancel_new_approval(editors):
    owner, editor, root = editors
    preset = owner.get(root + "/session").json()["presets"][0]
    prepared = owner.post(
        root + "/auditions/prepare",
        json=dict(
            preset_id=preset["id"],
            preset_hash=preset["hash"],
            audience="Curious adults",
            cast=preset["default_cast"],
        ),
    ).json()
    url = root + "/auditions/" + prepared["id"]
    old = dict(confirmation=prepared["confirmation"])
    admit(owner, url, old, preview=True)
    assert owner.post(url + "/cancel").status_code == 422
    first = owner.post(url + "/cancel", json=old)
    assert first.status_code == 200 and first.json()["status"] == "cancelled"
    assert owner.post(url + "/cancel", json=old).json() == first.json()
    new = dict(confirmation=first.json()["confirmation"])
    admit(editor, url, new, preview=True)
    assert owner.post(url + "/cancel", json=old).status_code == 409
    assert editor.get(url).json()["status"] == "queued"
    assert owner.get(root + "/funding").json()["held_credits"] == 3
    assert editor.post(url + "/cancel", json=new).status_code == 200
    assert owner.get(root + "/funding").json()["held_credits"] == 0
