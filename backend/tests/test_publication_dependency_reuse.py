"""Unchanged dependencies stay read once; access mutations remain authoritative."""

from collections import Counter
from io import BytesIO
from uuid import uuid4

import pytest
from sqlalchemy import event

from podgen.domain.contracts.common import RuntimeRef
from podgen.persistence.archive_authorization import archive_write


def ref():
    return RuntimeRef(record_kind="tool_execution", record_id=uuid4())


def test_1_20_100_batch_records_authorize_each_external_closure_once(repo, scope, producer, record_property):
    from podgen.persistence.artifact_batch import publish
    from podgen.persistence.publication_plan import PublicationBatch, RuntimeNode

    project = scope[0]
    policy = repo.create(
        project, "Policy", dict(policy_kind="data", rules={}), producer=producer, operation_id=uuid4()
    )
    root = ref()
    blob = repo.save_blob(project, BytesIO(b"public source"), "text/plain")
    direct = repo.save_blob(project, BytesIO(b"public result"), "text/plain")
    repo.append_runtime(
        project, root, dict(policy=policy.ref.model_dump(mode="json"), blob=blob.model_dump(mode="json"))
    )
    counts, measurements = Counter(), []

    def count(conn, cursor, statement, parameters, context, many):
        for kind, fragment in (
            ("artifact_frontier", "AS access_graph"),
            ("runtime_frontier", "WITH RECURSIVE runtime_reach"),
            ("provenance", "SELECT l.runtime_record_id,e.last_input_id"),
            ("blob_frontier", "FROM blobs b WHERE project_id="),
            ("membership", "SELECT role FROM project_members"),
            ("artifact_body", "SELECT * FROM artifact_revisions"),
            ("inserts", "INSERT INTO runtime_records"),
        ):
            if fragment in statement:
                counts[kind] += 1

    event.listen(repo.database.engine, "before_cursor_execute", count)
    try:
        for number in (1, 20, 100):
            counts.clear()
            nodes = tuple(
                RuntimeNode(
                    str(i),
                    ref(),
                    dict(
                        parent=root.model_dump(mode="json"),
                        policy=policy.ref.model_dump(mode="json"),
                        result=direct.model_dump(mode="json"),
                    ),
                )
                for i in range(number)
            )
            archive_write(
                repo,
                project,
                lambda tx, nodes=nodes: publish(repo, tx, project, PublicationBatch(runtimes=nodes)),
            )
            measurements.append(dict(records=number, **counts))
            assert counts["artifact_frontier"] == counts["runtime_frontier"] == 1
            assert counts["provenance"] == counts["blob_frontier"] == counts["membership"] == 1
            assert counts["artifact_body"] == 0 and counts["inserts"] == (number + 63) // 64
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", count)
    record_property("batch_dependency_reads", measurements)


@pytest.mark.parametrize("ending", ["rollback", "commit"])
def test_archive_callback_cannot_end_its_root_transaction(repo, scope, ending):
    def write(tx):
        getattr(tx, ending)()
        return "must not succeed"

    with pytest.raises(RuntimeError, match="publication_root_transaction_changed"):
        archive_write(repo, scope[0], write)


def test_root_replacement_failure_remains_sticky(repo, scope):
    from podgen.persistence.publication_scope import owner_for

    def write(tx):
        owner = owner_for(tx)
        tx.rollback()
        for _ in range(2):
            with pytest.raises(RuntimeError, match="publication_root_transaction_changed"):
                owner.sync()

    with pytest.raises(RuntimeError, match="publication_root_transaction_changed"):
        archive_write(repo, scope[0], write)

