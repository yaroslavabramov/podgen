"""Script tool checkpoints survive process loss, failed operations and access changes."""

import json
from types import SimpleNamespace

import pytest

from podgen.domain.errors import AccessDenied, Conflict
from podgen.persistence.database import query
from podgen.runtime.editorial.invocation.edits import changes
from podgen.runtime.editorial.invocation.research import ResearchHistory, execute_calls
from podgen.runtime.editorial.journal import WritingJournal
from podgen.writing.revision.document import ScriptDocument
from podgen.writing.revision.tools import definitions
from tests.support.model_step_publication import setup

SCRIPT = dict(utterances=[dict(speaker="A", text="Version 0.")])
CONTRACT = dict(definitions=[*definitions(("A",)), dict(name="read_source", parameters={"type": "object"})])


def call(i, name, **arguments):
    return dict(name=name, call_id=f"call{i}", arguments=json.dumps(arguments))


def edits(start, stop):
    return [
        call(i, "replace_text", index=0, quote=str(i), replacement=str(i + 1)) for i in range(start, stop)
    ]


def turn(history, document, calls, start=0, *, corpus=None, guard=None):
    step = dict(turn_index=start // 10, response_record_id=history.root["request_record_id"])
    return list(execute_calls(history, corpus, document, CONTRACT, calls, start, step, guard))


def test_long_revision_restores_every_edit_in_order_after_reopening(repo, scope):
    journal, root, *_ = setup(repo, scope)
    working = ScriptDocument(SCRIPT)
    history = ResearchHistory(journal, root, first=True)

    def cancelled():
        raise InterruptedError()

    with pytest.raises(InterruptedError):
        turn(history, ScriptDocument(SCRIPT), edits(0, 10), guard=cancelled)
    assert not changes(WritingJournal(repo, scope[0]), root)
    for start in range(0, 70, 10):
        results = turn(history, working, edits(start, start + 10), start)

    fresh = WritingJournal(repo, scope[0])
    restored = ScriptDocument(SCRIPT)
    restored.replay(changes(fresh, root))
    assert turn(ResearchHistory(fresh, root), restored, edits(60, 70), 60) == results
    assert restored.version == 70
    assert restored.script()["utterances"][0]["text"] == "Version 70."


def test_checkpoint_before_source_access_and_resume_in_order(repo, scope):
    _, root, *_ = setup(repo, scope)
    calls = [
        *edits(0, 1),
        call(1, "read_source", ref="S1"),
        call(2, "delete_text", index=0, quote="Version 0."),
        call(3, "replace_text", index=0, quote="Version 1.", replacement="Now."),
        call(4, "read_script", first_index=0, last_index=None),
    ]

    def read(*args, **kwargs):
        assert [r["call_index"] for r in changes(WritingJournal(repo, scope[0]), root)] == [0]
        raise InterruptedError()

    def resume(reader):
        fresh = WritingJournal(repo, scope[0])
        document = ScriptDocument(SCRIPT)
        document.replay(changes(fresh, root))
        return turn(
            ResearchHistory(fresh, root),
            document,
            calls,
            corpus=SimpleNamespace(execute=reader),
            guard=lambda: None,
        )

    with pytest.raises(InterruptedError):
        resume(read)
    results = resume(lambda *a, **k: dict(text="A source"))
    assert "error" in results[2]
    assert results[4]["version"] == 2 and results[4]["utterances"][0]["text"] == "Now."
    assert resume(lambda *a, **k: pytest.fail("source already read")) == results
    calls[-1]["arguments"] = "{}"
    with pytest.raises(Conflict, match="source_tool_call_changed"):
        resume(read)


def test_revoked_private_access_prevents_publication_of_the_entire_batch(repo, scope):
    journal, root, *_ = setup(repo, scope)
    history = ResearchHistory(journal, root)

    def role(value):
        with repo.database.transaction() as tx:
            query(
                tx,
                "UPDATE project_members SET role=:role WHERE project_id=:p AND actor_id=:a",
                role=value,
                p=scope[0],
                a=repo.actor_id,
            )

    with pytest.raises(AccessDenied):
        turn(history, ScriptDocument(SCRIPT), edits(0, 2), guard=lambda: role("editor"))
    role("owner")
    assert not changes(WritingJournal(repo, scope[0]), root)
