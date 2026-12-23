"""Structural revisions operate on a working copy and commit only the acknowledged version."""

from itertools import count

import pytest

from podgen.domain.canonical import digest
from podgen.runtime.editorial.revision import apply, operation
from podgen.writing.revision.document import ScriptDocument

SOURCE = dict(utterances=[dict(speaker="A", text="First words."), dict(speaker="B", text="One two three.")])
GAP = dict(minimum_words=7, target_words=9, current_words=5)


def finish(version, document, *, required=True, shortfall=None):
    readings = dict(
        reader=dict(
            findings=[dict(priority="important")] if required else [],
            revision_scope=dict(scale="whole_episode"),
        ),
        fact=dict(findings=[], revision_scope=dict(scale="none")),
    )
    return apply(
        operation(SOURCE, readings, 1, shortfall=shortfall),
        dict(version=version, composition_update=None),
        script=SOURCE,
        speakers=("A", "B"),
        composition=None,
        expected_hash=digest(SOURCE),
        document=document,
    )


def test_writing_tools_operate_in_speech_order_and_commit_by_version():
    working = ScriptDocument(SOURCE)
    receipts = []

    def edit(name, **args):
        result = working.execute(name, args, call_index=len(receipts))
        receipts.append(
            dict(turn_index=len(receipts), call_index=len(receipts), name=name, arguments=args, result=result)
        )
        return result

    assert edit("delete_text", index=1, quote="two") == dict(updated=1, version=1)
    assert edit("insert_text", before_index=1, utterances=[dict(speaker="A", text="New separate event.")])[
        "inserted"
    ] == [2]
    assert edit("move_text", first_index=2, last_index=1, before_index=0)["moved"] == [2, 1]
    assert edit("replace_text", index=0, quote="First", replacement="Last") == dict(updated=0, version=4)
    page = edit("read_script", first_index=1, last_index=None)
    assert [(u["index"], u["text"]) for u in page["utterances"]] == [(1, "One three."), (0, "Last words.")]
    assert page["version"] == 4 and "word_count" not in page
    assert SOURCE["utterances"][1]["text"] == "One two three."
    output, _, proof = finish(4, working)
    assert output == working.script()
    assert proof["application"]["edit_calls"] == [0, 1, 2, 3]
    with pytest.raises(ValueError, match="version_mismatch"):
        finish(3, working)
    receipts[1]["result"]["version"] += 1
    with pytest.raises(ValueError, match="replay_mismatch"):
        ScriptDocument(SOURCE).replay(receipts)


def test_invalid_edit_can_be_corrected_without_corrupting_the_draft():
    document = ScriptDocument(SOURCE)
    calls = count()

    def edit(name, args):
        return document.execute(name, args, call_index=next(calls))

    assert "error" in edit(
        "insert_text", dict(before_index=None, utterances=[dict(speaker="C", text="New.")])
    )
    assert "error" in edit("move_text", dict(first_index=0, last_index=1, before_index=1))
    assert "error" in edit("delete_text", dict(index=1, quote="unknown"))
    assert document.version == 0 and document.script() == SOURCE
    edit("replace_text", dict(index=1, quote=None, replacement="Yes. Yes."))
    assert "error" in edit("replace_text", dict(index=1, quote="Yes.", replacement="No."))
    assert document.version == 1
    assert edit("delete_text", dict(index=1, quote=None))["deleted"] == 1
    assert edit("insert_text", dict(before_index=None, utterances=[dict(speaker="B", text="Maybe.")]))[
        "inserted"
    ] == [2]
    assert "error" in edit("delete_text", dict(index=1, quote=None))
    assert document.script()["utterances"][-1]["text"] == "Maybe."
    assert finish(3, document)[2]["application"]["edit_calls"] == [3, 5, 6]


def test_short_script_can_still_be_saved_after_ending_the_length_only_turn():
    assert finish(0, ScriptDocument(SOURCE), required=False, shortfall=GAP)[0] == SOURCE
    with pytest.raises(ValueError, match="revision_is_noop"):
        finish(0, ScriptDocument(SOURCE))
    with pytest.raises(ValueError, match="revision_is_noop"):
        finish(0, ScriptDocument(SOURCE), shortfall=GAP)


def test_shortfall_revision_can_edit_joins_and_resume_without_counting_down_to_a_quota():
    session = ScriptDocument(SOURCE)
    receipts = []

    def edit(name, **arguments):
        turn = len(receipts)
        result = session.execute(name, arguments, call_index=turn)
        assert "words_missing" not in result and "word_count" not in result
        receipts.append(dict(turn_index=turn, call_index=turn, name=name, arguments=arguments, result=result))
        return result

    edit("replace_text", index=0, quote="words.", replacement="words from home.")
    edit("delete_text", index=1, quote="two")
    added = edit("insert_text", before_index=None, utterances=[dict(speaker="B", text="One more.")])
    session = ScriptDocument(SOURCE)
    session.replay(receipts)
    (index,) = added["inserted"]
    edit("replace_text", index=index, quote="One more.", replacement="Next.")
    edit("move_text", first_index=index, last_index=index, before_index=1)
    page = edit("read_script", first_index=0, last_index=1)
    output, _, proof = finish(session.version, session, required=False, shortfall=GAP)
    expected = ["First words from home.", "Next.", "One three."]
    assert [row["text"] for row in page["utterances"]] == expected
    assert [row["text"] for row in output["utterances"]] == expected
    assert len(proof["application"]["edit_calls"]) == session.version
