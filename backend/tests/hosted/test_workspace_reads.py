"""Browser refreshes must not hydrate the production journal or repeat authentication."""

from uuid import UUID

from sqlalchemy import event

from podgen.persistence.database import query
from podgen.web.jobs.notifications import _key

from .browser import client, create_show, episode_body, login, prefix
from .funding_support import credit


def test_workspace_reads_use_one_fresh_snapshot_even_with_a_worker(platform, issuer, database):
    with client(platform) as browser:
        session = login(browser, issuer)
        root = prefix(session)
        credit(database, UUID(session["workspaces"][0]["project_id"]), 30)
        body = episode_body(create_show(browser, root))
        assert browser.post(root + "/episodes", json=body).status_code == 201
        episode = "/episodes/" + body["run_id"]
        assert not browser.get(root + episode).json()["worker_available"]

        engine = platform.state.database.engine
        reads = []
        transactions = []

        def begin(connection):
            transactions.append(connection)

        def collect(connection, cursor, statement, parameters, context, many):
            reads.append(statement)

        with database.transaction() as tx:
            query(tx, "SELECT pg_advisory_xact_lock_shared(hashtextextended(:key,0))", key=_key(None, "paid"))
            event.listen(engine, "begin", begin)
            event.listen(engine, "before_cursor_execute", collect)
            try:
                for path in ("/session", "/shows", "/episodes", episode, episode + "/history", "/funding"):
                    reads.clear()
                    transactions.clear()
                    response = browser.get(root + path)
                    assert response.status_code == 200, path
                    assert len(transactions) == 1
                    assert len(reads) <= (3 if path == "/funding" else 2)
                    if path == episode:
                        assert response.json()["worker_available"]
                        assert sum(sql.count("pg_locks") for sql in reads) == 1
            finally:
                event.remove(engine, "begin", begin)
                event.remove(engine, "before_cursor_execute", collect)
        assert not browser.get(root + episode).json()["worker_available"]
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
