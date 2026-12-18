"""Milestones are a disposable, keyset-paginated view of immutable coordinator events."""

from uuid import uuid4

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
