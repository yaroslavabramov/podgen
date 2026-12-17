"""A generation retains its own exact permission and privacy boundary."""

from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from podgen.domain.errors import AccessDenied
from podgen.persistence.database import query
from podgen.persistence.dependencies import DependencyLedger
from podgen.persistence.execution import expansions, inputs
from podgen.persistence.execution.inputs import bind, refresh, refresh_stale
from podgen.persistence.execution.live import StaleInputs, authorize
from podgen.persistence.objects import FileObjectStore
from podgen.persistence.repository import Repository
from tests.factories import Factory
from tests.support.execution_input_sets import publish, source
from tests.support.migrations import migration_database as migration_database
from tests.support.model_step_publication import create_run


def _run(repo, scope, refs=None):
    project = scope[0]
    journal, command, _ = create_run(repo, scope)
    if refs is None:
        refs = [source(repo, project, body)[0] for body in (b"one", b"two", b"three")]
    sets = []
    for ref in refs:
        root = dict(purpose="generation", ref=ref.model_dump(mode="json"))
        sets.append(bind(repo, project, command.run_id, [root])["set_id"])
    return journal, command.run_id, sets


def _snapshot(db, project):
    with db.read_transaction() as tx:
        resources = "set_id,purpose,resource_kind,owner_project_id,identity"
        order = {
            "execution_input_resources": resources,
            "execution_binding_exceptions": resources,
            "execution_input_expansions": "set_id",
            "execution_input_sets": "generation",
        }
        return {
            table: query(tx, f"SELECT * FROM {table} WHERE project_id=:p ORDER BY {key}", p=project).all()
            for table, key in order.items()
        }


def _points(db, project):
    with db.read_transaction() as tx:
        return query(
            tx,
            """SELECT set_id,series_id,ordinal,active FROM execution_input_points
               WHERE project_id=:p ORDER BY ordinal,series_id""",
            p=project,
        ).all()


def _check_sharing(db, project, sets):
    points = _points(db, project)
    assert [row.set_id for row in points] == sets
    assert [row.ordinal for row in points] == list(range(len(sets)))
    assert len({row.series_id for row in points}) == 1
    assert all(row.active for row in points)
    with db.read_transaction() as tx:
        assert query(
            tx,
            """SELECT (SELECT count(*) FROM execution_series_resources WHERE project_id=:p)
                    = (SELECT count(*) FROM execution_input_resources WHERE project_id=:p AND set_id=:s)""",
            p=project,
            s=sets[-1],
        ).scalar_one()


def test_repair_preserves_untouched_prefixes_and_releases_only_unused_rows(repo, scope, monkeypatch):
    project, db = scope[0], repo.database
    _, _, sets = _run(repo, scope)
    _check_sharing(db, project, sets)
    before, points = _snapshot(db, project), _points(db, project)
    execute = expansions.query

    def interrupt(tx, sql, **params):
        nonlocal pages
        result = execute(tx, sql, **params)
        if expansions._PAGE in sql:
            pages += 1
            if pages == stop_after:
                raise RuntimeError("interrupted rebuild")
        return result

    # The first page shares a statement with the projection. Exercise both
    # rollback after that write and rollback after a subsequent page.
    for stop_after in (1, 2):
        pages = 0
        with monkeypatch.context() as failure:
            failure.setattr(expansions, "PAGE_SIZE", 1)
            failure.setattr(expansions, "query", interrupt)
            with pytest.raises(RuntimeError, match="interrupted rebuild"):
                refresh(repo, project, sets[1])
        assert pages == stop_after
        assert _snapshot(db, project) == before
        assert _points(db, project) == points

    refresh(repo, project, sets[1])
    assert _snapshot(db, project) == before
    retained = [row for row in _points(db, project) if row.series_id == points[0].series_id]
    assert [row.active for row in retained] == [True, False, True]
    # Both the active base and the inactive contribution in the middle are
    # still referenced. A direct deletion cannot bypass suffix cleanup.
    with db.transaction() as tx:
        for point in retained[:2]:
            with pytest.raises(IntegrityError) as error, tx.begin_nested():
                query(
                    tx,
                    """DELETE FROM execution_input_points
                       WHERE project_id=:p AND series_id=:series AND ordinal=:ordinal""",
                    p=project,
                    series=point.series_id,
                    ordinal=point.ordinal,
                )
            assert error.value.orig.sqlstate == "23503"
    assert _snapshot(db, project) == before
    refresh(repo, project, sets[2])
    assert _snapshot(db, project) == before
    assert [row for row in _points(db, project) if row.series_id == points[0].series_id] == [points[0]]

    # A multi-set rebuild shares only conditions derived anew in that transaction.
    with db.transaction() as tx:
        query(tx, "DELETE FROM execution_input_expansions WHERE project_id=:p", p=project)
    refresh_stale(repo, project, reversed(sets))
    assert _snapshot(db, project) == before
    _check_sharing(db, project, sets)


def test_unstamped_successors_still_cascade_from_the_exact_first_consumer(repo, scope, producer):
    project, db = scope[0], repo.database
    factory = Factory(repo, *scope, producer).setup()
    refs = [factory.source(label)[0].ref for label in ("one", "two", "three")]
    journal, run, sets = _run(repo, scope, refs)
    _check_sharing(db, project, sets)
    receipts = [
        publish(repo, project, dict(run_id=run), dict(set_id=s), dict(index=index))
        for index, s in enumerate(sets)
    ]
    with db.transaction() as tx:
        query(
            tx,
            "DELETE FROM execution_input_expansions WHERE project_id=:p AND set_id=:s",
            p=project,
            s=sets[-1],
        )
    DependencyLedger(repo).invalidate(project, refs[1], category="access", reason="withdrawn")
    with db.read_transaction() as tx:
        withdrawn = query(
            tx, "SELECT record_id FROM execution_record_withdrawals WHERE project_id=:p", p=project
        )
        assert {ref.record_id for ref in receipts[1:]} <= set(withdrawn.scalars())
    assert journal.read(receipts[0]) == dict(index=0)
    for ref in receipts[1:]:
        with pytest.raises(AccessDenied):
            journal.read(ref)
    with pytest.raises(AccessDenied):
        refresh_stale(repo, project, [sets[-1]])


def test_retirement_cannot_commit_a_missing_or_reactivated_prefix(repo, scope):
    project, db = scope[0], repo.database
    _, _, sets = _run(repo, scope)
    before = _snapshot(db, project)
    remove = "UPDATE execution_input_points SET active=false WHERE project_id=:p AND set_id=:s AND active"
    with pytest.raises(IntegrityError) as missing, db.transaction() as tx:
        query(tx, remove, p=project, s=sets[0])
        with pytest.raises(StaleInputs):
            authorize(repo, tx, project, sets[0])
        assert authorize(repo, tx, project, sets[-1], action=True)
    assert missing.value.orig.sqlstate == "23503"
    assert _snapshot(db, project) == before
    refresh(repo, project, sets[0])
    points = _points(db, project)
    with pytest.raises(IntegrityError) as reactivated, db.transaction() as tx:
        query(tx, remove, p=project, s=sets[0])
        query(
            tx,
            "UPDATE execution_input_points SET active=true WHERE project_id=:p AND set_id=:s AND NOT active",
            p=project,
            s=sets[0],
        )
    assert reactivated.value.orig.sqlstate == "23503"
    assert _points(db, project) == points


def test_resources_and_points_keep_exact_foreign_keys(repo, scope):
    project, db = scope[0], repo.database
    _, run, sets = _run(repo, scope)
    series = _points(db, project)[0].series_id
    with db.transaction() as tx:
        for sql in (
            """INSERT INTO execution_input_points(project_id,run_id,set_id,series_id,ordinal)
               VALUES(:p,:r,gen_random_uuid(),:series,3)""",
            """INSERT INTO execution_series_resources
               VALUES(:p,:r,:series,'evaluation','membership',:p,'unknown','{}',true,false,3)""",
        ):
            with pytest.raises(IntegrityError) as error, tx.begin_nested():
                query(tx, sql, p=project, r=run, series=series)
            assert error.value.orig.sqlstate == "23503"
    _check_sharing(db, project, sets)


def _populate_cumulative(db, tmp_path, monkeypatch):
    """Before 0067 the writer had to supply every previous reference on each insert."""

    def historical_store(tx, row, resources, versions, *, previous, additions):
        return expansions.store(tx, row, resources, versions, previous=previous, additions=row["roots"])

    project, actor, episode = uuid4(), uuid4(), uuid4()
    with db.transaction() as tx:
        query(tx, "INSERT INTO projects(project_id,namespace_kind) VALUES(:p,'tenant')", p=project)
        query(tx, "INSERT INTO project_members VALUES(:p,:a,'owner')", p=project, a=actor)
        query(tx, "INSERT INTO episodes VALUES(:p,:e)", p=project, e=episode)
    repo = Repository(db, FileObjectStore(tmp_path / "objects"), actor, purpose="evaluation")
    with monkeypatch.context() as patch:
        patch.setattr(inputs, "store", historical_store)
        _, run, sets = _run(repo, (project, episode))
    return repo, project, run, sets


def test_populated_series_round_trip_restores_every_slice_and_pending_binding(
    migration_database, tmp_path, monkeypatch
):
    db, migrate = migration_database
    migrate("0056_execution_input_series")
    repo, project, run, sets = _populate_cumulative(db, tmp_path, monkeypatch)
    _check_sharing(db, project, sets)
    with db.transaction() as tx:
        # The missing target belongs only to the last slice.
        query(
            tx,
            """INSERT INTO execution_series_resources
               SELECT project_id,run_id,series_id,'evaluation','runtime',project_id,
                      gen_random_uuid()::text,'{"record_kind":"user_input"}',true,true,ordinal
               FROM execution_input_points WHERE project_id=:p AND run_id=:r AND set_id=:s AND active""",
            p=project,
            r=run,
            s=sets[-1],
        )
    before = _snapshot(db, project)
    assert [row.set_id for row in before["execution_binding_exceptions"]] == [sets[-1]]
    migrate("0055_execution_state_changes", downgrade=True)
    assert _snapshot(db, project) == before
    migrate("0056_execution_input_series")
    assert _snapshot(db, project) == before
    with db.read_transaction() as tx:
        for set_id in sets[:-1]:
            assert authorize(repo, tx, project, set_id, action=True)
        with pytest.raises(AccessDenied):
            authorize(repo, tx, project, sets[-1])
    refresh(repo, project, sets[-1])
    with db.read_transaction() as tx:
        assert authorize(repo, tx, project, sets[-1], action=True)


def test_input_prefix_migration_preserves_each_identity_and_rebuild(
    migration_database, tmp_path, monkeypatch
):
    db, migrate = migration_database
    migrate("0066_journal_bytes")
    repo, project, run, sets = _populate_cumulative(db, tmp_path, monkeypatch)
    before = _snapshot(db, project)
    full = before["execution_input_sets"]
    assert [len(row.roots) for row in full] == [1, 2, 3]
    migrate("0067_input_roots")
    compact = _snapshot(db, project)
    assert [len(row.roots) for row in compact["execution_input_sets"]] == [1, 1, 1]
    for row in full:
        with db.read_transaction() as tx:
            assert inputs.get(tx, project, row.set_id) == dict(row._mapping)
        refresh(repo, project, row.set_id)
    with db.read_transaction() as tx:
        assert inputs.latest(tx, project, run)["roots"] == full[-1].roots
        for identity in sets:
            assert authorize(repo, tx, project, identity, action=True)
    migrate("0066_journal_bytes", downgrade=True)
    assert _snapshot(db, project) == before


def test_input_prefix_cannot_skip_a_generation(repo, scope):
    project = scope[0]
    _, run, _ = _run(repo, scope)
    with pytest.raises(IntegrityError) as error, repo.database.transaction() as tx:
        query(
            tx,
            """INSERT INTO execution_input_sets(project_id,run_id,set_id,generation,identity,roots)
            SELECT project_id,run_id,gen_random_uuid(),generation+2,'gap',roots
            FROM execution_input_sets WHERE project_id=:p AND run_id=:r AND generation=2""",
            p=project,
            r=run,
        )
    assert error.value.orig.sqlstate == "23503"
