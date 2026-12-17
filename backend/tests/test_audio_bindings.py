"""A synthesis checkpoint can reuse precise, freshly checked semantic input bindings."""

from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import event

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.persistence.database import query
from podgen.persistence.dependencies import DependencyLedger
from podgen.persistence.execution.inputs import bind, refresh
from podgen.persistence.private_journal.store import save
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.recording.journal import AudioJournal
from tests.support.execution_input_sets import isolated_series
from tests.support.private_journal_core import private as private_fixture

private = private_fixture


def _policy(repo, project, producer, *inputs):
    return repo.create(
        project,
        "Policy",
        dict(policy_kind="data", rules={"test": str(uuid4())}),
        producer=producer,
        operation_id=uuid4(),
        input_refs=inputs,
    ).ref


def _source(private, producer, *, extra=False):
    repo, project, command = private
    leaf = _policy(repo, project, producer)
    root = _policy(repo, project, producer, _policy(repo, project, producer, leaf))
    bound = bind(
        repo, project, command.run_id, [dict(purpose="evaluation", ref=root.model_dump(mode="json"))]
    )
    checkpoint = replace(command, input_set_id=bound["set_id"], kind="observation")
    save(WritingJournal(repo, project), checkpoint)
    journal = AudioJournal(repo, project, uuid4())
    payload = dict(root=root.model_dump(mode="json"))
    if extra:
        payload["second"] = _policy(repo, project, producer).model_dump(mode="json")
    result = journal.put("source", payload)
    with repo.database.transaction() as tx:
        query(
            tx,
            """INSERT INTO semantic_execution_links(project_id,runtime_record_id,entry_id)
                     VALUES(:p,:r,:e)""",
            p=project,
            r=result.record_id,
            e=checkpoint.entry_id,
        )
    return journal, payload, leaf, bound["set_id"]


@pytest.mark.parametrize("extra", [False, True])
def test_exact_bound_artifact_uses_live_decision_and_ordinary_edges_still_expand(private, producer, extra):
    journal, payload, leaf, set_id = _source(private, producer, extra=extra)
    repo, project = journal.repo, journal.project
    frontiers, decisions = [], []

    def observe(conn, cursor, sql, parameters, context, many):
        if "AS access_graph" in sql:
            frontiers.extend(map(str, parameters["ids"]))
        if "AS stale_sets" in sql:
            decisions.append(parameters)

    event.listen(repo.database.engine, "before_cursor_execute", observe)
    try:
        with journal.lock():
            assert journal.get("source") == payload
            journal.put_media(
                [(b"synthetic", "audio/wav")],
                lambda refs: {
                    "receipt": dict(audio=refs[0], source=journal.ref("source").model_dump(mode="json"))
                },
            )
            assert frontiers == ([payload["second"]["revision_id"]] * 2 if extra else [])
            assert len(decisions) == 2
            # Rebuilding a set must collect every dependency even when a
            # projection has been authorized earlier in this invocation.
            refresh(repo, project, set_id)
            assert str(leaf.revision_id) in frontiers
            DependencyLedger(repo).invalidate(project, leaf, reason="withdrawn", category="access")
            with pytest.raises(AccessDenied):
                journal.get("receipt")
            with pytest.raises(AccessDenied):
                journal.put("later", dict(source=journal.ref("source").model_dump(mode="json")))
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", observe)


def test_stale_bindings_rebuild_and_privacy_only_resources_never_grant_a_read(private, producer):
    journal, payload, _, set_id = _source(private, producer)
    repo, project = journal.repo, journal.project
    with repo.database.transaction() as tx:
        query(
            tx,
            "DELETE FROM execution_input_expansions WHERE project_id=:p AND set_id=:s",
            p=project,
            s=set_id,
        )
    assert journal.get("source") == payload
    series = isolated_series(repo, project, set_id)
    with repo.database.transaction() as tx:
        query(
            tx,
            """UPDATE execution_series_resources SET read_required=false
            WHERE project_id=:p AND series_id=:s AND resource_kind='artifact'""",
            p=project,
            s=series,
        )
    seen = []

    def observe(conn, cursor, sql, parameters, context, many):
        if "AS access_graph" in sql:
            seen.extend(map(str, parameters["ids"]))

    event.listen(repo.database.engine, "before_cursor_execute", observe)
    try:
        assert journal.get("source") == payload
        assert payload["root"]["revision_id"] in seen
        with pytest.raises(AccessDenied):
            repo.get_runtime_many(
                project,
                [RuntimeRef(record_id=journal.ref("source").record_id, record_kind="user_input")],
            )
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", observe)
