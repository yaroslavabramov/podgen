"""Browser refreshes must not hydrate the production journal or repeat authentication."""

from uuid import UUID

from sqlalchemy import event

from podgen.persistence.database import query

from .browser import client, create_show, episode_body, login, prefix


def test_workspace_reads_show_queued_work_without_a_worker(platform, issuer):
    with client(platform) as browser:
        session = login(browser, issuer)
        root = prefix(session)
        body = episode_body(create_show(browser, root))
        assert browser.post(root + "/episodes/start", json=body).status_code == 202
        episode = "/episodes/" + body["run_id"]
        assert browser.get(root + episode).json()["command_status"] == "queued"

        engine = platform.state.database.engine
        reads = []
        transactions = []

        def begin(connection):
            transactions.append(connection)

        def collect(connection, cursor, statement, parameters, context, many):
            reads.append(statement)

        event.listen(engine, "begin", begin)
        event.listen(engine, "before_cursor_execute", collect)
        try:
            for path in ("/session", "/shows", "/episodes", episode, episode + "/history"):
                reads.clear()
                transactions.clear()
                response = browser.get(root + path)
                assert response.status_code == 200, path
                assert len(transactions) == 1
                assert len(reads) <= 2
        finally:
            event.remove(engine, "begin", begin)
            event.remove(engine, "before_cursor_execute", collect)
        assert browser.post("/api/auth/logout").status_code == 204
        assert browser.get(root + episode).status_code == 401


def test_archived_engine_diagnostics_are_not_part_of_the_browser_contract(platform, issuer, database):
    with client(platform) as browser:
        session = login(browser, issuer)
        root = prefix(session)
        body = episode_body(create_show(browser, root))
        response = browser.post(root + "/episodes", json=body)
        assert response.status_code == 201
        with database.transaction() as tx:
            query(
                tx,
                """UPDATE episode_production_runs SET status='needs_attention',
                       progress=progress || jsonb_build_object('error_code','InternalStorageError')
                    WHERE project_id=:p AND run_id=:r""",
                p=UUID(session["workspaces"][0]["project_id"]),
                r=UUID(body["run_id"]),
            )
        detail = browser.get(root + "/episodes/" + body["run_id"])
        assert detail.json()["error_code"] == "needs_attention"
        assert "InternalStorageError" not in browser.get(root + "/episodes").text
