"""Shared writer identity, lineage and bounded multirow behavior."""

from uuid import uuid4

from sqlalchemy import event

from podgen.persistence.archive_authorization import archive_write
from podgen.persistence.artifact_batch import publish
from podgen.persistence.database import query
from podgen.persistence.publication_plan import ArtifactNode, PublicationBatch


def test_more_than_64_nodes_remain_one_atomic_publication_with_bounded_statements(repo, scope, producer):
    nodes = tuple(
        ArtifactNode(
            str(i),
            "Policy",
            dict(policy_kind="data", rules=dict(index=i)),
            producer,
            uuid4(),
            input_keys=("0",) if i else (),
        )
        for i in range(130)
    )
    counts, pages = [], []
    project = scope[0]

    def version(tx):
        return query(tx, "SELECT validity_version FROM projects WHERE project_id=:p", p=project).scalar_one()

    with repo.database.read_transaction() as tx:
        initial = version(tx)

    def capture(conn, cursor, statement, parameters, context, many):
        if statement.startswith("INSERT INTO artifact_revisions"):
            counts.append(len(parameters))
        if "INSERT INTO revision_links" in statement:
            pages.append(statement)

    event.listen(repo.database.engine, "before_cursor_execute", capture)
    try:
        batch = PublicationBatch(artifacts=nodes)
        first = archive_write(repo, scope[0], lambda tx: publish(repo, tx, scope[0], batch))
        second = archive_write(repo, scope[0], lambda tx: publish(repo, tx, scope[0], batch))
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", capture)
    assert first == second and len(first) == 130
    assert len(counts) == 3 and max(counts) <= 64 * 15
    assert len(pages) == 3 and all("INSERT INTO artifact_dependencies" in sql for sql in pages)
    ids = {item.ref.revision_id for item in first.values()}
    with repo.database.read_transaction() as tx:
        assert version(tx) == initial + len(nodes)
        revisions = (
            query(tx, "SELECT revision_id FROM artifact_revisions WHERE project_id=:p", p=project)
            .scalars()
            .all()
        )
        assert len(revisions) == len(ids) and set(revisions) == ids
        expected = {(item, nodes[0].revision_id) for item in ids - {nodes[0].revision_id}}
        for table in ("revision_links", "artifact_dependencies"):
            rows = query(tx, f"SELECT consumer_id,input_id FROM {table} WHERE project_id=:p", p=project)
            assert set(rows) == expected
