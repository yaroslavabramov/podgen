"""The cost of a runtime result must not multiply by its editorial generations."""

from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import event

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.persistence.database import query
from podgen.persistence.execution.inputs import bind
from podgen.persistence.private_journal.writer import commit
from podgen.persistence.read_authorization import read_operation
from tests.test_catalog import catalog as catalog_fixture
from tests.test_private_journal_core import private as private_fixture

private = private_fixture
catalog = catalog_fixture


def test_audio_style_read_checks_overlapping_generations_once_per_snapshot(private):
    repo, project, command = private
    roots = []
    for revision in range(10):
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
            expected_revision=revision,
        )
        commit(repo, project, checkpoint)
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
    payload = {"results": [ref.model_dump(mode="json") for ref in roots]}
    repo.append_runtime(project, subject, payload, audience="evaluator")
    checks = []

    def observe(connection, cursor, sql, parameters, context, many):
        if "AS stale_set" in sql and "execution_input_expansions" in sql:
            checks.append(parameters)

    event.listen(repo.database.engine, "before_cursor_execute", observe)
    try:
        with read_operation(repo):
            assert repo.get_runtime(project, subject) == payload
            assert len(checks) == 1 and len(checks[0]["sets"]) == 10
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
            assert len(checks) == 1
        with pytest.raises(AccessDenied):
            repo.get_runtime(project, subject)
        assert len(checks) == 2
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
    with repo.database.transaction() as tx:
        verified = query(
            tx,
            """INSERT INTO execution_input_resources
            (project_id,run_id,set_id,purpose,resource_kind,owner_project_id,identity,binding,read_required,
             privacy_required,verified_binding)
            VALUES(:p,:r,:s,'evaluation','runtime',:p,:id,'{"record_kind":"user_input"}',true,true,true)
            RETURNING verified_binding""",
            p=project,
            r=command.run_id,
            s=command.input_set_id,
            id=str(ref.record_id),
        ).scalar_one()
        assert not verified
    with pytest.raises(AccessDenied), repo.database.read_transaction() as tx:
        authorize(repo, tx, project, command.input_set_id)
    repo.append_runtime(project, ref, {"late": True})
    with repo.database.read_transaction() as tx:
        assert authorize(repo, tx, project, command.input_set_id)
