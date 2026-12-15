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
        SELECT :p,gen_random_uuid(),:a,'{}','test' FROM generate_series(1,:n) RETURNING run_id""",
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
