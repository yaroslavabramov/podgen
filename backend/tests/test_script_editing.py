"""Structural revisions operate on a working copy and commit only the acknowledged version."""

import pytest

from podgen.domain.canonical import digest
from podgen.runtime.editorial.revision import apply, operation
from podgen.writing.revision.document import ScriptDocument
from podgen.writing.revision.session import RevisionSession

SOURCE = dict(utterances=[dict(speaker="A", text="First words."), dict(speaker="B", text="One two three.")])
GAP = dict(minimum_words=7, target_words=9, current_words=5)


def finish(version, receipts, *, required=True):
    readings = dict(
        reader=dict(findings=[dict(priority="important")] if required else []), fact=dict(findings=[])
    )
    return apply(
        operation(SOURCE, readings, 1, shortfall=GAP),
        dict(version=version, composition_update=None),
        script=SOURCE,
        speakers=("A", "B"),
        composition=None,
        expected_hash=digest(SOURCE),
        receipts=receipts,
    )


def test_writing_tools_operate_in_speech_order_and_commit_by_version():
    working = RevisionSession(SOURCE, minimum=7)
    receipts = []

    def edit(name, **args):
        result = working.execute(name, args, turn=len(receipts))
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
    with pytest.raises(ValueError, match="repairs_unfinished"):
        finish(4, receipts)
    assert edit("finish_edits", version=4) == dict(version=4, words_missing=0)
    assert SOURCE["utterances"][1]["text"] == "One two three."
    output, _, proof = finish(4, receipts)
    assert output == working.script()
    assert proof["application"]["edit_calls"] == [0, 1, 2, 3]
    with pytest.raises(ValueError, match="version_mismatch"):
        finish(3, receipts)
    receipts[1]["result"]["version"] += 1
    with pytest.raises(ValueError, match="replay_mismatch"):
        finish(4, receipts)


def test_invalid_edit_can_be_corrected_without_corrupting_the_draft():
    document = ScriptDocument(SOURCE)
    assert "error" in document.execute(
        "insert_text", dict(before_index=None, utterances=[dict(speaker="C", text="New.")])
    )
    assert "error" in document.execute("move_text", dict(first_index=0, last_index=1, before_index=1))
    assert "error" in document.execute("delete_text", dict(index=1, quote="unknown"))
    assert document.version == 0 and document.script() == SOURCE
    document.execute("replace_text", dict(index=1, quote=None, replacement="Yes. Yes."))
    assert "error" in document.execute("replace_text", dict(index=1, quote="Yes.", replacement="No."))
    assert document.version == 1
    assert document.execute("delete_text", dict(index=1, quote=None))["deleted"] == 1
    assert document.execute(
        "insert_text", dict(before_index=None, utterances=[dict(speaker="B", text="Maybe.")])
    )["inserted"] == [2]
    assert "error" in document.execute("delete_text", dict(index=1, quote=None))
    assert document.script()["utterances"][-1]["text"] == "Maybe."


def test_short_script_can_still_be_saved_after_ending_the_length_only_turn():
    assert finish(0, [], required=False)[0] == SOURCE
    with pytest.raises(ValueError, match="revision_is_noop"):
        finish(0, [])


def test_repair_handoff_checks_the_version_and_can_be_retried():
    session = RevisionSession(SOURCE, minimum=7)
    assert "error" in session.execute("finish_edits", dict(version=0), turn=0)
    session.execute("delete_text", dict(index=1, quote="two"), turn=1)
    assert "error" in session.execute("finish_edits", dict(version=0), turn=2)
    handoff = session.execute("finish_edits", dict(version=1), turn=3)
    assert handoff == dict(version=1, words_missing=3)
    assert "error" in session.execute("delete_text", dict(index=0, quote=None), turn=3)
    assert session.execute("finish_edits", dict(version=1), turn=4) == handoff


@pytest.mark.parametrize("timing_only", [True, False])
def test_expand_a_scene_in_place_and_edit_the_join_even_after_reaching_minimum(timing_only):
    session = RevisionSession(SOURCE, minimum=7, timing_only=timing_only)
    receipts = []

    def edit(name, **arguments):
        turn = len(receipts)
        result = session.execute(name, arguments, turn=turn)
        receipts.append(dict(turn_index=turn, call_index=turn, name=name, arguments=arguments, result=result))
        return result

    if not timing_only:
        edit("replace_text", index=0, quote="First", replacement="Last")
        assert edit("finish_edits", version=1)["words_missing"] == 2

    assert edit("replace_text", index=0, quote="words.", replacement="words from home.")["words_missing"] == 0
    assert edit("delete_text", index=1, quote="two")["words_missing"] == 1
    added = edit("insert_text", before_index=None, utterances=[dict(speaker="B", text="One more.")])
    assert added["words_missing"] == 0
    (index,) = added["inserted"]
    assert edit("replace_text", index=index, quote="One more.", replacement="Next.")["words_missing"] == 0
    assert edit("move_text", first_index=index, last_index=index, before_index=1)["words_missing"] == 0
    page = edit("read_script", first_index=0, last_index=1)
    output, _, proof = finish(session.version, receipts, required=not timing_only)
    expected = ["First words from home." if timing_only else "Last words from home.", "Next.", "One three."]
    assert [row["text"] for row in page["utterances"]] == expected
    assert [row["text"] for row in output["utterances"]] == expected
    assert len(proof["application"]["edit_calls"]) == session.version


def test_short_insert_recounts_the_gap_and_resumes_without_reopening_repairs():
    session = RevisionSession(SOURCE, minimum=7)
    receipts = []

    def edit(name, **arguments):
        turn = len(receipts)
        result = session.execute(name, arguments, turn=turn)
        receipts.append(dict(turn_index=turn, call_index=turn, name=name, arguments=arguments, result=result))
        return result

    assert edit("delete_text", index=1, quote="three.") == dict(updated=1, version=1)
    assert edit("finish_edits", version=1)["words_missing"] == 3
    assert (
        edit("insert_text", before_index=1, utterances=[dict(speaker="A", text="Here.")])["words_missing"]
        == 2
    )
    assert edit("read_script", first_index=0, last_index=1)["words_missing"] == 2
    assert edit("finish_edits", version=2)["words_missing"] == 2
    session = RevisionSession(SOURCE, minimum=7)
    session.replay(receipts)
    assert session.continuation()["words_missing"] == 2
    assert (
        edit("insert_text", before_index=1, utterances=[dict(speaker="B", text="More than enough.")])[
            "words_missing"
        ]
        == 0
    )
    assert finish(3, receipts)[0] == session.script()
