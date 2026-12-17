"""Reading retained results must not require a fresh model-use grant."""

from uuid import uuid4

import pytest
from sqlalchemy import event

from podgen.domain.errors import AccessDenied
from podgen.persistence.database import json_text, query
from podgen.persistence.dependencies import DependencyLedger
from podgen.persistence.execution.inputs import bind, publish_with_refresh, refresh
from podgen.persistence.execution.live import StaleInputs, authorize
from podgen.persistence.read_authorization import authorization_state, authorized_read
from tests.factories import Factory
from tests.support.execution_input_sets import inputs, publish


def test_evaluator_refresh_preserves_generation_denial(repo, scope):
    journal, root, bound, ref, blob = inputs(repo, scope, generation=True)
    receipt = publish(repo, scope[0], root, bound, dict(full="retained result"))
    journal.record(dict(bytes=blob.model_dump(mode="json")))
    # Force the path used by old archives after topology changes.
    with repo.database.transaction() as tx:
        query(tx, "UPDATE projects SET validity_version=validity_version+1 WHERE project_id=:p", p=scope[0])
    refresh(repo, scope[0], bound["set_id"])
    assert journal.read(receipt) == dict(full="retained result")
    with pytest.raises(AccessDenied), repo.database.read_transaction() as tx, authorized_read(repo, tx):
        authorize(repo, tx, scope[0], bound["set_id"], action=True)
    with pytest.raises(AccessDenied):
        bind(repo, scope[0], root["run_id"], [dict(purpose="generation", ref=ref.model_dump(mode="json"))])
    with repo.database.transaction() as tx:
        query(
            tx, "DELETE FROM project_members WHERE project_id=:p AND actor_id=:a", p=scope[0], a=repo.actor_id
        )
    with pytest.raises(AccessDenied):
        journal.read(receipt)


def test_new_generation_binding_still_rejects_private_bytes(repo, scope):
    journal, root, _, ref, blob = inputs(repo, scope)
    journal.record(dict(bytes=blob.model_dump(mode="json")))
    with pytest.raises(AccessDenied):
        bind(repo, scope[0], root["run_id"], [dict(purpose="generation", ref=ref.model_dump(mode="json"))])


def test_unrelated_revisions_and_quality_changes_do_not_rebuild_retained_inputs(repo, scope, producer):
    f = Factory(repo, *scope, producer).setup()
    journal, root, bound, ref, blob = inputs(repo, scope, generation=True)
    saved = publish(repo, f.project, root, bound, dict(result="retained"))
    writes = []

    def observe(connection, cursor, sql, parameters, context, many):
        if sql.lstrip().startswith(
            ("INSERT INTO execution_input_", "UPDATE execution_input_", "DELETE FROM execution_input_")
        ):
            writes.append(sql)

    event.listen(repo.database.engine, "before_cursor_execute", observe)
    try:
        note = f.note()
        DependencyLedger(repo).invalidate(f.project, note.ref, category="quality", reason="superseded")
        assert journal.read(saved) == dict(result="retained")
        assert (
            bind(
                repo, f.project, root["run_id"], [dict(purpose="generation", ref=ref.model_dump(mode="json"))]
            )["set_id"]
            == bound["set_id"]
        )
        publish(repo, f.project, root, bound, dict(result="another"))
        journal.record(dict(alias=blob.model_dump(mode="json")))
        assert journal.read(saved) == dict(result="retained")
        with repo.database.read_transaction() as tx, pytest.raises(AccessDenied):
            authorize(repo, tx, f.project, bound["set_id"], action=True)
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", observe)
    assert not writes


def test_incomplete_or_invalid_owner_versions_cannot_grant_access(repo, scope):
    project = scope[0]
    _, _, bound, *_ = inputs(repo, scope)
    with repo.database.transaction() as tx:
        invalid = [
            None,
            [],
            "bad",
            {},
            {str(project): -1},
            {str(project): 10**40},
            {str(project): "1"},
            {str(project): 0, str(uuid4()): 0},
        ]
        for value in invalid:
            query(
                tx,
                """UPDATE execution_input_expansions SET owner_versions=CAST(:v AS jsonb)
                   WHERE project_id=:p AND set_id=:s""",
                v=json_text(value),
                p=project,
                s=bound["set_id"],
            )
            with authorized_read(repo, tx), pytest.raises(StaleInputs):
                authorize(repo, tx, project, bound["set_id"])
    assert publish_with_refresh(repo, project, lambda tx: authorize(repo, tx, project, bound["set_id"]))
    missing = uuid4()
    with pytest.raises(AccessDenied):
        publish_with_refresh(repo, project, lambda tx: authorize(repo, tx, project, missing))


def test_legacy_sets_refresh_by_page_and_a_late_failure_cannot_grant_earlier_pages(repo, scope, monkeypatch):
    from podgen.persistence.execution import inputs as binder
    from podgen.persistence.execution.live import INPUT_BATCH, authorize_many

    project = scope[0]
    _, root, bound, *_ = inputs(repo, scope)
    with repo.database.transaction() as tx:
        # An archive with intact manifests and missing disposable metadata.
        rows = query(
            tx,
            """WITH archived AS (
               INSERT INTO evaluation_writing_runs(project_id,run_id,actor_id,input_fingerprint,manifest_id,status)
               SELECT project_id,gen_random_uuid(),actor_id,input_fingerprint,manifest_id,status
               FROM evaluation_writing_runs CROSS JOIN generate_series(1,:n)
               WHERE project_id=:p AND run_id=:run RETURNING run_id
            )
            INSERT INTO execution_input_sets
            SELECT s.project_id,a.run_id,gen_random_uuid(),0,s.identity,CAST(:roots AS json)
            FROM execution_input_sets s CROSS JOIN archived a
            WHERE s.project_id=:p AND s.set_id=:s RETURNING set_id""",
            n=INPUT_BATCH + 1,
            roots=json_text(bound["roots"]),
            p=project,
            run=root["run_id"],
            s=bound["set_id"],
        )
        ids = rows.scalars().all()
    requested = [(identity, True) for identity in ids]
    pages, refresh_page = [], binder._refresh_page

    def count(repo, project, keys, tx):
        pages.append(len(keys))
        return refresh_page(repo, project, keys, tx)

    monkeypatch.setattr(binder, "_refresh_page", count)
    assert publish_with_refresh(repo, project, lambda tx: authorize_many(repo, tx, project, requested))
    assert sorted(pages) == [1, INPUT_BATCH]
    with repo.database.transaction() as tx:
        query(
            tx,
            "DELETE FROM execution_input_expansions WHERE project_id=:p AND set_id=:s",
            p=project,
            s=ids[-1],
        )
    with repo.database.read_transaction() as tx, authorized_read(repo, tx):
        with pytest.raises(StaleInputs) as stale:
            authorize_many(repo, tx, project, requested)
        assert stale.value.set_ids == (ids[-1],)
        assert not authorization_state(repo, tx).completed
