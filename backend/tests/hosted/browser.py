"""Exercise the real browser session, same-origin and pricing contracts with a simulated issuer."""

from uuid import uuid4

from fastapi.testclient import TestClient


def client(app):
    return TestClient(app, base_url=app.state.config.provider.public_origin, follow_redirects=False)


def login(browser, issuer, *, subject=None):
    login = browser.get("/api/auth/login")
    assert login.status_code == 303
    state, code = issuer.code(login.headers["location"], subject or str(uuid4()))
    callback = browser.get("/api/auth/callback", params={"state": state, "code": code})
    assert callback.status_code == 303, callback.text
    session = browser.get("/api/session")
    assert session.status_code == 200, session.text
    browser.headers.update(
        {"Origin": issuer.settings.public_origin, "X-Podgen-CSRF": session.json()["csrf_token"]}
    )
    return session.json()


def prefix(session):
    return "/api/workspaces/" + session["workspaces"][0]["project_id"]


def create_show(browser, root, *, name="Unsolved questions"):
    session = browser.get(root + "/session")
    assert session.status_code == 200, session.text
    preset = session.json()["presets"][0]
    body = dict(
        show_id=str(uuid4()),
        name=name,
        audience="Curious adults",
        preset_id=preset["id"],
        preset_hash=preset["hash"],
    )
    show = browser.post(root + "/shows", json=body)
    assert show.status_code == 201, show.text
    return show.json()


def episode_body(show, *, minutes=15):
    return dict(
        show_id=show["id"],
        show_revision=show["revision"],
        run_id=str(uuid4()),
        minutes=minutes,
        knowledge_cutoff="2026-12-01",
        topic="How was the link established?",
    )
