"""A catalogue rollout must not change an already approved purchase."""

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
