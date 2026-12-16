"""Milestones are a disposable, keyset-paginated view of immutable coordinator events."""

from uuid import uuid4

from sqlalchemy import event

from podgen.persistence.database import query
from tests.support.migrations import migration_database as migration_database


def _runs(tx, project, actor, count=1):
    return (
        query(
            tx,
            """INSERT INTO episode_production_runs(project_id,run_id,actor_id,configuration,configuration_hash)
        SELECT :p,gen_random_uuid(),:a,
            jsonb_build_object('topic','History','output_language','en','format','solo','target_seconds',900),
            'test' FROM generate_series(1,:n) RETURNING run_id""",
            p=project,
            a=actor,
            n=count,
        )
        .scalars()
        .all()
    )


def _events(tx, project, run_id):
    query(
        tx,
        """INSERT INTO episode_production_events(project_id,run_id,revision,payload)
        SELECT :p,:r,n,jsonb_build_object('phase','writing', 'status',
            CASE WHEN n IN (1,2,3) THEN 'running' WHEN n IN (4,5) THEN 'assembled' ELSE 'accepted' END,
            'desired_state', CASE WHEN n=2 THEN 'paused' ELSE 'running' END)
        FROM generate_series(1,7) n ORDER BY n""",
        p=project,
        r=run_id,
    )


def test_backfill_and_live_writers_produce_the_same_timeline(migration_database):
    db, migrate = migration_database
    project, actor = uuid4(), uuid4()
    migrate("0045_runtime_reference_walk")
    with db.transaction() as tx:
        query(tx, "INSERT INTO projects(project_id,namespace_kind) VALUES(:p,'tenant')", p=project)
        original, current = _runs(tx, project, actor, 2)
        _events(tx, project, original)
    migrate("0046_episode_milestones")
    with db.transaction() as tx:
        _events(tx, project, current)
        for identity in (original, current):
            entries = query(
                tx,
                """SELECT revision,milestone FROM episode_milestones WHERE project_id=:p AND run_id=:r
                ORDER BY revision""",
                p=project,
                r=identity,
            )
            assert list(entries) == [
                (1, "writing"),
                (2, "paused"),
                (3, "resumed"),
                (4, "recorded"),
                (5, "updated"),
                (6, "accepted"),
            ]


def _nodes(plan):
    yield plan
    for child in plan.get("Plans", ()):
        yield from _nodes(child)


def test_history_reads_one_page_and_list_probes_the_lock_table_once(web):
    client, store, config, _ = web
    db = store.repo.database
    with db.transaction() as tx:
        run_id = _runs(tx, config.project, config.actor, count=60)[0]
        query(
            tx,
            """INSERT INTO episode_production_events(project_id,run_id,revision,payload)
            SELECT :p,:r,n,jsonb_build_object('phase','writing','status','running',
                'desired_state', CASE WHEN n>4096 AND n%2=1 THEN 'paused' ELSE 'running' END)
            FROM generate_series(1,4198) n ORDER BY n""",
            p=config.project,
            r=run_id,
        )
    statements = []

    def capture(conn, cursor, statement, parameters, context, many):
        statements.append((statement, parameters))

    url = f"/api/episodes/{run_id}/history"
    event.listen(db.engine, "before_cursor_execute", capture)
    try:
        page = client.get(url).json()
        assert len(client.get("/api/episodes").json()["items"]) == 50
    finally:
        event.remove(db.engine, "before_cursor_execute", capture)
    assert [r["revision"] for r in page] == list(range(4198, 4098, -1))
    older = client.get(url, params={"before": page[-1]["revision"]}).json()
    assert [(r["revision"], r["milestone"]) for r in older] == [
        (4098, "resumed"),
        (4097, "paused"),
        (1, "writing"),
    ]
    assert client.get(url, params={"before": 1}).json() == []
    with db.read_transaction() as tx:
        plans = [
            tx.exec_driver_sql("EXPLAIN (ANALYZE, FORMAT JSON) " + sql, params).scalar_one()[0]["Plan"]
            for sql, params in statements
        ]
    nodes = [node for plan in plans for node in _nodes(plan)]
    assert sum(n["Actual Loops"] for n in nodes if n.get("Function Name") == "pg_lock_status") <= 1
    assert not any(n.get("Relation Name") == "episode_production_events" for n in nodes)


def test_library_seeks_identifiers_and_stops_at_the_page_on_reused_plans(repo):
    """A stable SQL call count must not conceal a scan per status poll."""
    from psycopg import sql
    from sqlalchemy import text
    from sqlalchemy.dialects.postgresql import dialect

    from podgen.web.library import statement

    project, actor = uuid4(), repo.actor_id
    with repo.database.transaction() as tx:
        for table in ("episode_production_runs", "web_commands", "web_episodes"):
            query(tx, f"CREATE TEMP TABLE {table} (LIKE public.{table} INCLUDING ALL) ON COMMIT DROP")
        ids = sorted(_runs(tx, project, actor, count=4096))
        query(tx, "ANALYZE episode_production_runs")
        db = tx.connection.driver_connection
        for filters in ({}, {"before": ids[80]}, {"identity": ids[0]}):
            limit = 1 if "identity" in filters else 51
            params = dict(p=project, a=actor, lim=51, **filters)
            prepared = text(statement(**filters)).compile(dialect=dialect(paramstyle="numeric_dollar"))
            values = sql.SQL(",").join(sql.Literal(params[key]) for key in prepared.positiontup)
            db.execute("PREPARE library_page AS " + str(prepared))
            try:
                for mode in ("force_generic_plan", "force_custom_plan"):
                    db.execute("SET LOCAL plan_cache_mode = " + mode)
                    explain = sql.SQL("EXPLAIN (ANALYZE, FORMAT JSON) EXECUTE library_page({})").format(
                        values
                    )
                    plan = db.execute(explain).fetchone()[0][0]["Plan"]
                    assert plan["Actual Rows"] == limit
                    visits = sum(
                        node["Actual Loops"] * (node["Actual Rows"] + node.get("Rows Removed by Filter", 0))
                        for node in _nodes(plan)
                        if node.get("Relation Name") == "episode_production_runs"
                    )
                    assert 0 < visits <= limit + 1
            finally:
                db.execute("DEALLOCATE library_page")
