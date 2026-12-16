from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from uuid import UUID, uuid4

from podgen.persistence.database import one
from podgen.web.app import create_app

from .browser import client, create_show, episode_body, login, prefix
from .funding_support import credit


def test_security_headers_session_origin_and_off_by_default_registration(platform, issuer):
    config = replace(platform.state.config, registration="closed")
    closed = create_app(config, identity_transport=issuer.client._transport)
    with client(closed) as browser:
        response = browser.get("/api/auth/login")
        assert "no-store" in response.headers["cache-control"]
        assert "httponly" in response.headers["set-cookie"].lower()
        assert "secure" in response.headers["set-cookie"].lower()
        assert "samesite=lax" in response.headers["set-cookie"].lower()
        state, code = issuer.code(response.headers["location"], str(uuid4()))
        callback = browser.get("/api/auth/callback", params=dict(code=code, state=state))
        assert callback.status_code == 403
        assert browser.get("/api/session").status_code == 401
    with client(platform) as browser:
        assert browser.get("/api/shows").status_code == 404
        assert browser.get("/api/session", headers={"Host": "foreign.example"}).status_code == 403
        assert browser.get("http://podgen.example/api/session").status_code == 403
        me = login(browser, issuer)
        root = prefix(me)
        assert set(me) == {"account_id", "csrf_token", "workspaces"}
        assert "actor_id" not in browser.get(root + "/session").text
        assert browser.post("/api/auth/logout", headers={"Origin": "https://evil.example"}).status_code == 403
        assert browser.post("/api/auth/logout", headers={"X-Podgen-CSRF": "other"}).status_code == 403
        assert browser.post("/api/auth/logout").status_code == 204
        assert browser.get(root + "/shows").status_code == 401


def test_project_scope_works_with_shared_shows_and_direct_ids(platform, issuer):
    with client(platform) as owner:
        visitor = client(platform)
        a = login(owner, issuer)
        b = login(visitor, issuer)
        root, other = prefix(a), prefix(b)
        show = create_show(owner, root)
        body = episode_body(show)
        prepared = owner.post(root + "/episodes", json=body)
        assert prepared.status_code == 201, prepared.text
        base = f"/episodes/{body['run_id']}"
        for path in (
            base,
            base + "/history",
            base + "/plan",
            base + "/script",
            base + "/audio?revision=0",
            base + "/sources",
            base + "/findings",
            base + "/download/script?revision=0",
        ):
            assert visitor.get(root + path).status_code == 404
            assert visitor.get(other + path).status_code == 404
        assert visitor.get(other + "/shows").json() == []
        member = root + "/members/" + b["account_id"]
        assert owner.put(member, json=dict(role="viewer", expected_revision=0)).status_code == 200
        assert visitor.get(root + "/shows").json() == [show]
        assert visitor.get(root + base).status_code == 200
        assert visitor.get(root + base + "/editorial").status_code == 404
        assert visitor.post(root + base + "/pause", json=dict(expected_command_id=None)).status_code == 403
        assert visitor.get(root + "/funding").status_code == 403
        assert visitor.get(root + "/members").status_code == 403
        assert owner.put(member, json=dict(role="editor", expected_revision=1)).status_code == 200
        assert visitor.put(root + base + "/archive", json={"archived": True}).status_code == 200
        assert visitor.post(root + "/episodes/start/quote", json=episode_body(show)).status_code == 403
        assert owner.put(member, json=dict(role=None, expected_revision=2)).status_code == 200
        assert visitor.get(root + base).status_code == 404
        assert visitor.get(root + "/shows").status_code == 404
        visitor.close()


def test_last_credit_and_exact_http_replay(platform, issuer, database):
    with client(platform) as browser:
        session = login(browser, issuer)
        root = prefix(session)
        project = UUID(session["workspaces"][0]["project_id"])
        show = create_show(browser, root)
        credit(database, project, 30)
        bodies = [episode_body(show), episode_body(show)]
        url = root + "/episodes/start"
        quotes = [browser.post(url + "/quote", json=body) for body in bodies]
        assert [q.status_code for q in quotes] == [200, 200], [q.text for q in quotes]
        assert browser.get(root + "/episodes").json()["items"] == []
        assert browser.post(url, json=bodies[0]).status_code == 409

        def start(index):
            headers = {"X-Podgen-Quote": quotes[index].json()["quote_hash"]}
            return browser.post(url, json=bodies[index], headers=headers)

        with ThreadPoolExecutor(2) as threads:
            responses = list(threads.map(start, (0, 1)))
        assert sorted(r.status_code for r in responses) == [202, 409], [r.text for r in responses]
        index = next(i for i, r in enumerate(responses) if r.status_code == 202)
        original = responses[index].json()
        assert original["command_status"] == "queued"
        balance = browser.get(root + "/funding").json()
        assert balance["held_credits"] == 30 and balance["available_credits"] == 0
        platform.state.available = lambda *a, **kw: False
        assert start(index).json() == original
        assert browser.get(root + "/funding").json() == balance
        assert browser.post(url + "/quote", json=bodies[index]).json() == quotes[index].json()
        assert (
            browser.post(
                url,
                json=dict(bodies[index], minutes=20),
                headers={"X-Podgen-Quote": quotes[index].json()["quote_hash"]},
            ).status_code
            == 409
        )
        with database.read_transaction() as tx:
            for table in ("web_commands", "web_episodes", "episode_production_runs", "web_spend_admissions"):
                assert one(tx, f"SELECT count(*) n FROM {table} WHERE project_id=:p", p=project)["n"] == 1
        assert (
            browser.post(
                root + "/episodes/" + original["run_id"] + "/pause",
                json=dict(expected_command_id=original["command_id"]),
            ).status_code
            == 200
        )
        assert browser.get(root + "/funding").json()["held_credits"] == 0
        assert start(index).json()["command_status"] == "cancelled"


def test_no_start_or_resume_above_server_offer_or_without_worker(platform, issuer, database):
    with client(platform) as browser:
        session = login(browser, issuer)
        root = prefix(session)
        project = UUID(session["workspaces"][0]["project_id"])
        credit(database, project, 60)
        show = create_show(browser, root)
        body = episode_body(show)
        over = dict(body, writing_max_cost_usd="24.99")
        for route in ("/episodes", "/episodes/start/quote"):
            error = browser.post(root + route, json=over)
            assert error.status_code == 422 and error.json()["code"] == "episode_budget_unavailable", (
                error.text
            )
        assert browser.get(root + "/episodes").json()["items"] == []
        prepared = browser.post(root + "/episodes", json=body)
        assert prepared.status_code == 201
        command = dict(command_id=str(uuid4()), operation="resume", expected_revision=0)
        url = root + "/episodes/" + body["run_id"] + "/commands"
        quote = browser.post(url + "/quote", json=command)
        assert quote.status_code == 200, quote.text
        assert browser.post(url, json=command).status_code == 409
        headers = {"X-Podgen-Quote": quote.json()["quote_hash"]}
        platform.state.available = lambda *a, **kw: False
        failure = browser.post(url, json=command, headers=headers)
        assert failure.status_code == 503 and "retry-after" in failure.headers
        assert browser.get(root + "/funding").json()["held_credits"] == 0
        platform.state.available = lambda *a, **kw: True
        result = browser.post(url, json=command, headers=headers)
        assert result.status_code == 202, result.text
        assert browser.post(url, json=command, headers=headers).json() == result.json()
        assert browser.get(root + "/funding").json()["held_credits"] == 30
        assert (
            browser.post(
                root + "/episodes/" + body["run_id"] + "/pause",
                json=dict(expected_command_id=command["command_id"]),
            ).status_code
            == 200
        )


def test_approved_preview_scoped_consent_and_lost_reply(platform, issuer, database):
    with client(platform) as browser:
        session = login(browser, issuer)
        root = prefix(session)
        credit(database, UUID(session["workspaces"][0]["project_id"]), 10)
        preset = browser.get(root + "/session").json()["presets"][0]
        body = dict(
            preset_id=preset["id"],
            preset_hash=preset["hash"],
            audience="Interested listeners",
            cast=preset["default_cast"],
        )
        saved = browser.post(root + "/auditions/prepare", json=body)
        assert saved.status_code == 200, saved.text
        assert not {"cost", "max_cost_usd", "prepared", "project_id", "actor_id"} & saved.json().keys()
        base = root + "/auditions/" + saved.json()["id"]
        consent = dict(confirmation=saved.json()["confirmation"])
        quoted = browser.post(base + "/quote", json=consent)
        assert quoted.status_code == 200, quoted.text
        assert quoted.json()["total_credits"] == 3
        headers = {"X-Podgen-Quote": quoted.json()["quote_hash"]}
        assert browser.post(base + "/start", json=consent).status_code == 409
        result = browser.post(base + "/start", json=consent, headers=headers)
        assert result.status_code == 202, result.text
        assert browser.post(base + "/start", json=consent, headers=headers).json() == result.json()
        assert browser.get(root + "/funding").json()["held_credits"] == 3
        assert browser.get(base + "/audio").status_code == 409
        cancel = browser.post(base + "/cancel", json=consent)
        assert cancel.status_code == 200, cancel.text
        assert browser.get(root + "/funding").json()["held_credits"] == 0
        assert browser.post(base + "/start", json=consent, headers=headers).status_code == 409


def test_frontend_schema_describes_permissions_and_safe_public_data(platform, issuer):
    with client(platform) as browser:
        response = browser.get("/openapi.json")
        assert response.status_code == 200
        schema = response.json()
        paths = schema["paths"]
        root = "/api/workspaces/{project_id}"
        assert root + "/episodes/{identity}/editorial" not in paths
        assert "actor_id" not in response.text
        assert "admission_id" not in response.text
        assert "secret" not in response.text
        ids = set()
        for path, operations in paths.items():
            for method, op in operations.items():
                assert op["operationId"] not in ids
                ids.add(op["operationId"])
                params = {p["name"]: p for p in op.get("parameters", [])}
                if method in ("post", "put"):
                    assert params["X-Podgen-CSRF"]["required"] and params["Origin"]["required"]
                if path.startswith(root):
                    assert op["security"] == [{"Session": []}]
                    assert params["project_id"]["in"] == "path"
                if path.endswith("/start"):
                    assert params["X-Podgen-Quote"]["required"]
                if path.endswith(("/audio", "/sample")):
                    assert {"Range", "If-Range"} <= params.keys()
                    responses = op["responses"]
                    assert {"206", "416"} <= responses.keys()
                    assert "ETag" in responses["200"]["headers"]
                    assert "Content-Range" in responses["206"]["headers"]
                    if method == "get":
                        assert {"audio/wav", "multipart/byteranges"} <= responses["206"]["content"].keys()
                    else:
                        assert "content" not in responses["206"]
                if (
                    "200" in op["responses"]
                    and method == "get"
                    and "application/json" in op["responses"]["200"].get("content", {})
                ):
                    assert op["responses"]["200"]["content"]["application/json"]["schema"]
                if path.endswith("/download/{kind}"):
                    content = op["responses"]["200"]["content"]
                    assert content["application/json"]["schema"]["$ref"].endswith("/Acceptance")
                    assert content["text/plain"]["schema"]["type"] == "string"
                assert op["responses"]["422"]["content"]["application/json"]["schema"]["$ref"].endswith(
                    "/Error"
                )


def test_hosted_preparation_replay_and_quote_use_current_state(platform, issuer, database):
    with client(platform) as browser:
        session = login(browser, issuer)
        root = prefix(session)
        credit(database, UUID(session["workspaces"][0]["project_id"]), 100)
        body = episode_body(create_show(browser, root))
        create = root + "/episodes"
        original = browser.post(create, json=body)
        assert original.status_code == 201
        assert browser.post(create, json=body).json() == original.json()
        assert browser.post(create, json=dict(body, minutes=30)).status_code == 409
        paused = browser.post(create + "/" + body["run_id"] + "/pause", json=dict(expected_command_id=None))
        assert paused.status_code == 200
        assert browser.post(create + "/start/quote", json=body).status_code == 409
        assert browser.get(root + "/funding").json()["held_credits"] == 0


def test_hosted_streaming_request_size_and_failure_redaction(platform, issuer, monkeypatch, caplog):
    from podgen.web import library

    def failing_read(*args, **kwargs):
        raise RuntimeError("test-secret-in-driver-diagnostic")

    with client(platform) as browser:
        session = login(browser, issuer)
        root = prefix(session)
        missing = browser.get(root + "/unknown")
        assert missing.status_code == 404 and missing.json() == {"code": "not_found"}
        path = root + "/shows"
        result = browser.post(path, content=iter([b"a" * 200000, b"b" * 62000, b"c" * 20000]))
        assert result.status_code == 413
        assert (
            browser.post(
                path, content=iter([b"{", b"}"]), headers={"Content-Type": "application/json"}
            ).status_code
            == 422
        )
        assert browser.get(root + "/funding", params={"before": 2**63}).status_code == 422
        monkeypatch.setattr(library, "shows", failing_read)
        failure = browser.get(path)
        assert failure.status_code == 500 and failure.json() == {"code": "internal_error"}
        assert "RuntimeError" in caplog.text
        assert "test-secret-in-driver-diagnostic" not in caplog.text
        assert failure.headers["cache-control"] == "no-store"
