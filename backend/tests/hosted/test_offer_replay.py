"""A catalogue rollout must not change an already approved purchase."""

from contextlib import closing
from dataclasses import replace
from uuid import UUID, uuid4

import pytest

from podgen.persistence.database import one
from podgen.web.bundles import Installer

from .browser import client, create_show, episode_body, login, prefix


def rollout(app, project, *, install):
    config = app.state.config
    bundle = config.bundle.model_copy(deep=True)
    bundle.presets[0].id = "new-offer"
    if install:
        database = app.state.database
        installer = Installer(database, app.state.objects, bundle, bundle.fingerprint)
        with database.transaction() as tx:
            actor = one(tx, "SELECT actor_id FROM web_workspaces WHERE project_id=:p", p=project)
            installer(tx, project, actor["actor_id"])
    app.state.config = replace(config, bundle=bundle, bundle_hash=bundle.fingerprint)


def preview(browser, root, preset, audience):
    row = browser.post(
        root + "/auditions/prepare",
        json=dict(
            preset_id=preset["id"], preset_hash=preset["hash"], audience=audience, cast=preset["default_cast"]
        ),
    )
    assert row.status_code == 200, row.text
    return root + "/auditions/" + row.json()["id"], {"confirmation": row.json()["confirmation"]}


@pytest.mark.parametrize("installed,denied", [(False, 503), (True, 422)])
def test_replay_preserves_existing_commands_but_new_work_requires_an_active_preset(
    platform, issuer, database, installed, denied
):
    with client(platform) as browser:
        me = login(browser, issuer)
        project = UUID(me["workspaces"][0]["project_id"])
        root = prefix(me)
        preset = browser.get(root + "/session").json()["presets"][0]
        show = create_show(browser, root)
        start = root + "/episodes/start"
        body = episode_body(show)
        clip, consent = preview(browser, root, preset, "First")
        other, pending = preview(browser, root, preset, "Second")
        prepared = episode_body(show)
        assert browser.post(root + "/episodes", json=prepared).status_code == 201
        commands = root + "/episodes/" + prepared["run_id"] + "/commands"
        command = dict(command_id=str(uuid4()), operation="run", expected_revision=0)
        admissions = []
        for sale, request in (
            (clip + "/start", consent),
            (start, body),
            (commands, command),
        ):
            admitted = browser.post(sale, json=request)
            assert admitted.status_code == 202, admitted.text
            admissions.append((sale, request, admitted.json()))
        rollout(platform, project, install=installed)
        options = browser.get(root + "/session").json()
        assert options["presets_available"] is installed
        assert options["paid_previews"] is installed
        assert options["paid_actions"]
        assert [p["id"] for p in options["presets"]] == (["new-offer"] if installed else [])
        assert browser.post(other + "/start", json=pending).status_code == denied
        assert browser.post(start, json=episode_body(show)).status_code == denied
        platform.state.available = lambda *a, **kw: False
        for sale, request, original in admissions:
            replay = browser.post(sale, json=request)
            assert replay.status_code == 202 and replay.json() == original


@pytest.mark.parametrize("service", ["preview", "episode", "command"])
def test_replay_belongs_to_the_original_member_and_grant(platform, issuer, database, service):
    with client(platform) as owner, closing(client(platform)) as editor:
        me = login(owner, issuer)
        other = login(editor, issuer)
        root = prefix(me)
        member = root + "/members/" + other["account_id"]
        invite = dict(role="editor", expected_revision=0)
        assert owner.put(member, json=invite).status_code == 200
        if service == "preview":
            preset = editor.get(root + "/session").json()["presets"][0]
            path, request = preview(editor, root, preset, "Listeners")
            sale = path + "/start"
        else:
            request = episode_body(create_show(owner, root))
            path = root + "/episodes/start"
            if service == "command":
                assert owner.post(root + "/episodes", json=request).status_code == 201
                path = root + "/episodes/" + request["run_id"] + "/commands"
                request = dict(command_id=str(uuid4()), operation="run", expected_revision=0)
            sale = path
        assert editor.post(sale, json=request).status_code == 202
        assert owner.post(sale, json=request).status_code == 409
        assert owner.put(member, json=dict(role=None, expected_revision=1)).status_code == 200
        assert editor.post(sale, json=request).status_code == 404
        assert owner.put(member, json=dict(invite, expected_revision=2)).status_code == 200
        assert editor.post(sale, json=request).status_code == 409


def test_show_create_replays_revision_one_but_update_still_requires_a_current_offer(platform, issuer):
    with client(platform) as owner, closing(client(platform)) as editor:
        me = login(owner, issuer)
        root = prefix(me)
        other = login(editor, issuer)
        member = root + "/members/" + other["account_id"]
        assert owner.put(member, json=dict(role="editor", expected_revision=0)).status_code == 200
        preset = owner.get(root + "/session").json()["presets"][0]
        cast = preset["default_cast"]
        cast["hosts"][0]["manner"] = "Use short examples."
        show = dict(
            show_id=str(uuid4()),
            name="History",
            audience="Listeners",
            preset_id=preset["id"],
            preset_hash=preset["hash"],
            cast=cast,
        )
        catalog = root + "/shows"
        identity = catalog + "/" + show["show_id"]
        first = owner.post(catalog, json=show)
        assert first.status_code == 201, first.text
        assert first.json()["cast"]["hosts"][0]["manner_preset"] is None
        assert editor.post(catalog, json=show).status_code == 409
        update = dict(show, expected_revision=1, name="History in pictures")
        del update["show_id"]
        changed = editor.put(identity, json=update)
        assert changed.status_code == 200 and changed.json()["revision"] == 2
        assert editor.put(identity, json=update).status_code == 409
        rollout(platform, UUID(me["workspaces"][0]["project_id"]), install=False)
        assert owner.post(catalog, json=show).json() == first.json()
        assert owner.post(catalog, json=dict(show, name="Other")).status_code == 409
        assert owner.post(catalog, json=dict(show, show_id=str(uuid4()))).status_code == 503
        assert owner.put(identity, json=dict(update, expected_revision=2)).status_code == 503
        assert owner.get(catalog).json() == [changed.json()]
        assert owner.put(member, json=dict(role=None, expected_revision=1)).status_code == 200
        assert editor.post(catalog, json=show).status_code == 404
