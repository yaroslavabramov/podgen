"""The cost of a runtime result must not multiply by its editorial generations."""

from dataclasses import replace
from io import BytesIO
from uuid import uuid4

import pytest
from sqlalchemy import event

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.persistence.database import query
from podgen.persistence.execution.inputs import bind
from podgen.persistence.private_journal.store import save
from podgen.persistence.read_authorization import read_operation
from podgen.runtime.editorial.journal import WritingJournal
from tests.support.catalog import catalog as catalog_fixture
from tests.support.execution_input_sets import isolated_series
from tests.support.private_journal_core import private as private_fixture

private = private_fixture
catalog = catalog_fixture


@pytest.mark.parametrize("generations", [1, 10, 65])
def test_audio_style_read_checks_overlapping_generations_once_per_snapshot(private, generations):
    repo, project, command = private
    roots = []
    for revision in range(generations):
        source = RuntimeRef(record_kind="user_input", record_id=uuid4())
        repo.append_runtime(project, source, {"step": revision})
        bound = bind(
            repo, project, command.run_id, [dict(purpose="evaluation", ref=source.model_dump(mode="json"))]
        )
        checkpoint = replace(
            command,
            kind="observation",
            operation_id=uuid4(),
            input_set_id=bound["set_id"],
            entry_id=uuid4(),
            attempt=None,
        )
        save(WritingJournal(repo, project), checkpoint)
        result = RuntimeRef(record_kind="tool_execution", record_id=uuid4())
        repo.append_runtime(project, result, {"stage": revision}, audience="evaluator")
        with repo.database.transaction() as tx:
            query(
                tx,
                """INSERT INTO semantic_execution_links(project_id,runtime_record_id,entry_id)
                     VALUES(:p,:r,:e)""",
                p=project,
                r=result.record_id,
                e=checkpoint.entry_id,
            )
        roots.append(result)
    subject = RuntimeRef(record_kind="tool_execution", record_id=uuid4())
    audio = repo.save_blob(project, BytesIO(b"synthetic audio"), "audio/wav")
    payload = {
        "audio": audio.model_dump(mode="json"),
        "results": [ref.model_dump(mode="json") for ref in roots],
    }
    repo.append_runtime(project, subject, payload, audience="evaluator")
    checks, frontiers = [], []

    def observe(connection, cursor, sql, parameters, context, many):
        if "SELECT l.runtime_record_id,e.input_set_id" in sql or "FROM blobs b WHERE project_id=" in sql:
            frontiers.append(parameters)
        if "AS stale_set" in sql and "execution_input_expansions" in sql:
            checks.append(parameters)

    event.listen(repo.database.engine, "before_cursor_execute", observe)
    try:
        with read_operation(repo):
            assert repo.get_runtime(project, subject) == payload
            # The root and its semantic children share a query with the WAV.
            assert len(frontiers) == 1
            assert frontiers[0]["ids"] == [subject.record_id]
            expected_batches = (generations + 63) // 64
            assert len(checks) == expected_batches
            requested = [
                identity
                for check in checks
                for identity in (check["sets"] if "sets" in check else [check["single_set"]])
            ]
            assert len(set(requested)) == len(requested) == generations
            # A separate transaction commits a withdrawal while this local reader still owns its snapshot.
            with repo.database.transaction() as tx:
                query(
                    tx,
                    """INSERT INTO execution_record_withdrawals VALUES(:p,:r,:event,'withdrawn')""",
                    p=project,
                    r=source.record_id,
                    event=uuid4(),
                )
            assert repo.get_runtime(project, subject) == payload
            assert len(checks) == expected_batches
        with pytest.raises(AccessDenied):
            repo.get_runtime(project, subject)
        assert expected_batches < len(checks) <= 2 * expected_batches
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", observe)


def test_prepared_foreign_catalog_binding_observes_revocation(private, catalog):
    from podgen.domain.contracts.common import ArtifactRef
    from podgen.persistence.catalog import ConfigRefResolver
    from podgen.persistence.execution.live import authorize
    from podgen.persistence.read_authorization import authorized_read

    repo, project, command = private
    owner, tenant = catalog
    assert tenant == project
    reference = ArtifactRef.model_validate(owner.policies["source"])
    resolver = ConfigRefResolver(repo)
    publication = resolver.publish(owner.project, reference, [project])
    bound = bind(
        repo, project, command.run_id, [dict(purpose="generation", ref=reference.model_dump(mode="json"))]
    )
    with repo.database.read_transaction() as tx, authorized_read(repo, tx):
        assert authorize(repo, tx, project, bound["set_id"], action=True)
    # Insert the live denial without changing the expansion version. The negative lookup must see it.
    with repo.database.transaction() as tx:
        query(
            tx, "INSERT INTO catalog_revocations VALUES(:id,'withdrawn',now())", id=publication.publication_id
        )
    with pytest.raises(AccessDenied), repo.database.read_transaction() as tx, authorized_read(repo, tx):
        authorize(repo, tx, project, bound["set_id"], action=True)


def test_unverified_binding_can_resolve_when_immutable_target_arrives(private):
    from podgen.persistence.execution.live import authorize

    repo, project, command = private
    ref = RuntimeRef(record_kind="user_input", record_id=uuid4())
    series = isolated_series(repo, project, command.input_set_id)
    with repo.database.transaction() as tx:
        query(
            tx,
            """INSERT INTO execution_series_resources
            (project_id,run_id,series_id,purpose,resource_kind,owner_project_id,identity,binding,read_required,
             privacy_required)
            VALUES(:p,:r,:s,'evaluation','runtime',:p,:id,'{"record_kind":"user_input"}',true,true)""",
            p=project,
            r=command.run_id,
            s=series,
            id=str(ref.record_id),
        )
        assert query(
            tx,
            "SELECT identity FROM execution_binding_exceptions WHERE project_id=:p AND set_id=:s",
            p=project,
            s=command.input_set_id,
        ).scalars().all() == [str(ref.record_id)]
    with pytest.raises(AccessDenied), repo.database.read_transaction() as tx:
        authorize(repo, tx, project, command.input_set_id)
    repo.append_runtime(project, ref, {"late": True})
    with repo.database.read_transaction() as tx:
        assert authorize(repo, tx, project, command.input_set_id)
    # Repairing the row removes the exception; a rolled-back edit must restore
    # both the resource and its projected exception together.
    with repo.database.transaction() as tx:
        scope = dict(p=project, s=command.input_set_id, series=series, id=str(ref.record_id))
        pending = """SELECT count(*) FROM execution_binding_exceptions
                     WHERE project_id=:p AND set_id=:s AND identity=:id"""
        with tx.begin_nested() as savepoint:
            query(
                tx,
                """UPDATE execution_series_resources SET binding=binding
                         WHERE project_id=:p AND series_id=:series AND identity=:id""",
                **scope,
            )
            assert query(tx, pending, **scope).scalar_one() == 0
            savepoint.rollback()
        assert query(tx, pending, **scope).scalar_one() == 1
        query(
            tx,
            """DELETE FROM execution_series_resources
                     WHERE project_id=:p AND series_id=:series AND identity=:id""",
            **scope,
        )
        assert query(tx, pending, **scope).scalar_one() == 0


def test_private_entry_denial_closes_legacy_artifact_links_like_a_full_graph_read(private, producer):
    repo, project, command = private
    save(WritingJournal(repo, project), command)
    artifact = repo.create(
        project,
        "Policy",
        dict(policy_kind="data", rules={"synthetic": True}),
        producer=producer,
        operation_id=uuid4(),
    )
    with repo.database.transaction() as tx:
        query(
            tx,
            """INSERT INTO semantic_execution_links(project_id,artifact_revision_id,entry_id)
               VALUES(:p,:a,:e)""",
            p=project,
            a=artifact.ref.revision_id,
            e=command.entry_id,
        )
    bound = bind(
        repo, project, command.run_id, [dict(purpose="generation", ref=artifact.ref.model_dump(mode="json"))]
    )
    with repo.database.transaction() as tx:
        query(
            tx,
            "INSERT INTO execution_entry_denials VALUES(:p,:e,:event,'withdrawn')",
            p=project,
            e=command.entry_id,
            event=uuid4(),
        )
    with pytest.raises(AccessDenied):
        repo.get(project, artifact.ref)
    from podgen.persistence.execution.live import authorize

    for action in (False, True):
        with repo.database.read_transaction() as tx, pytest.raises(AccessDenied):
            authorize(repo, tx, project, bound["set_id"], action=action)


@pytest.mark.parametrize("cached", [False, True])
def test_blob_frontier_longer_than_runtime_frontier_cannot_skip_a_late_withdrawal(repo, scope, cached):
    from contextlib import nullcontext

    from podgen.persistence.runtime_graph import runtime_graph
    from tests.authorization_helpers import withdraw_blob

    project = scope[0]
    blobs = [repo.save_blob(project, BytesIO(str(i).encode()), "audio/wav") for i in range(65)]
    ref = RuntimeRef(record_kind="user_input", record_id=uuid4())
    body = dict(clips=[blob.model_dump(mode="json") for blob in blobs])
    repo.append_runtime(project, ref, body)
    batches, closures = [], []

    def count(connection, cursor, sql, parameters, context, many):
        if "WITH RECURSIVE runtime_reach" in sql:
            closures.append(parameters)
        if "FROM blobs b WHERE project_id=" in sql:
            batches.append(parameters["keys"])

    with runtime_graph(repo) if cached else nullcontext():
        if cached:
            assert repo.get_runtime(project, ref) == body
        event.listen(repo.database.engine, "before_cursor_execute", count)
        try:
            assert repo.get_runtime(project, ref) == body
        finally:
            event.remove(repo.database.engine, "before_cursor_execute", count)
        if cached:
            assert not closures and [len(batch) for batch in batches] == [64, 1]
            withdrawn = next(blob for blob in blobs if blob.storage_key == batches[-1][0])
        else:
            assert len(closures) == 1 and not batches
            withdrawn = blobs[-1]
        withdraw_blob(repo, project, withdrawn)
        with pytest.raises(AccessDenied):
            repo.get_runtime(project, ref)
