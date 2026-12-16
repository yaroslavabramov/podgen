"""A catalogue rollout must not change an already approved purchase."""

from contextlib import closing
from dataclasses import replace
from uuid import UUID, uuid4

import pytest

from podgen.persistence.database import one
from podgen.web.bundles import Installer

from .browser import client, create_show, episode_body, login, prefix
from .funding_support import credit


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


def quoted(browser, url, body):
    reply = browser.post(url, json=body)
    assert reply.status_code == 200, reply.text
    return reply.json()


def buy(browser, url, body, quote):
    return browser.post(url, json=body, headers={"X-Podgen-Quote": quote["quote_hash"]})


@pytest.mark.parametrize("installed,denied", [(False, 503), (True, 422)])
def test_replay_preserves_approved_terms_but_new_sales_require_an_active_offer(
    platform, issuer, database, installed, denied
):
    with client(platform) as browser:
        me = login(browser, issuer)
        project = UUID(me["workspaces"][0]["project_id"])
        root = prefix(me)
        credit(database, project, 200)
        preset = browser.get(root + "/session").json()["presets"][0]
        show = create_show(browser, root)
        start = root + "/episodes/start"
        body = episode_body(show)
        clip, consent = preview(browser, root, preset, "First")
        other, pending = preview(browser, root, preset, "Second")
        unapproved = quoted(browser, other + "/quote", pending)
        prepared = episode_body(show)
        assert browser.post(root + "/episodes", json=prepared).status_code == 201
        commands = root + "/episodes/" + prepared["run_id"] + "/commands"
        command = dict(command_id=str(uuid4()), operation="run", expected_revision=0)
        purchases = []
        for path, sale, request in (
            (clip, clip + "/start", consent),
            (start, start, body),
            (commands, commands, command),
        ):
            quote = quoted(browser, path + "/quote", request)
            admitted = buy(browser, sale, request, quote)
            assert admitted.status_code == 202, admitted.text
            purchases.append((path, sale, request, quote, admitted.json()))
        before = browser.get(root + "/funding").json()
        rollout(platform, project, install=installed)
        options = browser.get(root + "/session").json()
        assert options["presets_available"] is installed
        assert options["paid_previews"] is installed
        assert options["paid_actions"]
        assert [p["id"] for p in options["presets"]] == (["new-offer"] if installed else [])
        assert browser.post(other + "/quote", json=pending).status_code == denied
        assert buy(browser, other + "/start", pending, unapproved).status_code == denied
        assert browser.post(start + "/quote", json=episode_body(show)).status_code == denied
        platform.state.available = lambda *a, **kw: False
        for path, sale, request, quote, original in purchases:
            assert quoted(browser, path + "/quote", request) == quote
            replay = buy(browser, sale, request, quote)
            assert replay.status_code == 202 and replay.json() == original
        assert browser.get(root + "/funding").json() == before


@pytest.mark.parametrize("service", ["preview", "episode", "command"])
def test_replay_belongs_to_the_original_member_and_grant(platform, issuer, database, service):
    with client(platform) as owner, closing(client(platform)) as editor:
        me = login(owner, issuer)
        other = login(editor, issuer)
        root = prefix(me)
        credit(database, UUID(me["workspaces"][0]["project_id"]), 100)
        member = root + "/members/" + other["account_id"]
        invite = dict(role="editor", can_spend=True, expected_revision=0)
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
        price = path + "/quote"
        quote = quoted(editor, price, request)
        assert buy(editor, sale, request, quote).status_code == 202
        before = owner.get(root + "/funding").json()
        assert owner.post(price, json=request).status_code == 409
        assert buy(owner, sale, request, quote).status_code == 409
        assert owner.put(member, json=dict(role=None, expected_revision=1)).status_code == 200
        assert editor.post(price, json=request).status_code == 404
        assert buy(editor, sale, request, quote).status_code == 404
        assert owner.put(member, json=dict(invite, expected_revision=2)).status_code == 200
        assert editor.post(price, json=request).status_code == 409
        assert buy(editor, sale, request, quote).status_code == 409
        assert owner.get(root + "/funding").json() == before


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
