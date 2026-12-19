"""A dialogue repair includes its consequences, without granting an independent rewrite."""

from copy import deepcopy

import pytest

import podgen.runtime.editorial.revision as script_revision
from podgen.domain.canonical import digest
from podgen.domain.errors import ContractError
from podgen.writing.prompts import load_role
from podgen.writing.reading_audit.registry import schema
from podgen.writing.reading_audit.validation import validate
from podgen.writing.revision.context import COMPACT_VERSION, DIALOGUE_VERSION
from podgen.writing.revision.verification import bind_assignments, compare_turns
from tests.reading_audit_cases import recheck_context, report
from tests.revision_cases import reviews_for, scope


def script(*texts):
    return dict(utterances=[dict(speaker=("ПАВЕЛ", "АННА")[i % 2], text=t) for i, t in enumerate(texts)])


def operation(before, readings, version=DIALOGUE_VERSION):
    return script_revision.operation(before, readings, 0, revision_context_contract=version)


def apply(before, selection, edits):
    return script_revision.apply(
        selection,
        dict(edits=edits, composition_update=None),
        script=before,
        composition=None,
        speakers=["ПАВЕЛ", "АННА"],
        expected_hash=digest(before),
    )


@pytest.mark.parametrize(
    "origin,setup,reply,updated,answer",
    [
        ("reader", "Два завода работали полгода.", "Полгода?", "Работали два завода.", "Сразу два?"),
        (
            "fact",
            "Книга оправдала Томсона.",
            "Хоть кого-то оправдали.",
            "Репутация Томсона улучшилась.",
            None,
        ),
    ],
)
def test_author_can_fix_the_reply_only_with_its_setup(origin, setup, reply, updated, answer):
    before = script(setup, reply + " А что Филд?", "Он искал деньги.")
    readings = reviews_for(before, setup)
    if origin == "reader":
        readings["reader"], readings["fact"] = readings["fact"], readings["reader"]
    legacy = operation(before, readings, COMPACT_VERSION)
    selection = operation(before, readings)
    assert selection["targets"][:-1] == legacy["targets"]
    assert script_revision.model_operation(selection)["targets"][-1] == dict(
        target_id="T2", utterance_index=1, text=reply, reply_to=0
    )
    edit = dict(operation="replace", target_id="T1", text=updated)
    dependent = dict(operation="delete", target_id="T2")
    if answer:
        dependent.update(operation="replace", text=answer)
    with pytest.raises(ValueError, match="revision_reply_requires_setup_edit"):
        apply(before, selection, [dependent])
    with pytest.raises(ValueError, match="revision_reply_requires_setup_edit"):
        apply(
            before,
            selection,
            [dependent, dict(operation="insert", target_id="B1", utterances=before["utterances"][:1])],
        )
    with pytest.raises(ValueError, match="revision_target_not_offered"):
        apply(before, legacy, [edit, dependent])
    current, state, proof = apply(before, selection, [dependent, edit])
    assert current == script(updated, (answer + " " if answer else "") + "А что Филд?", "Он искал деньги.")


def test_no_permission_chaining_or_duplicate_grants_and_either_speaker_can_reply():
    old = script("Начало.", "Книга.", "Эта книга важна.", "Почему?")
    readings = reviews_for(old, "Книга.", index=1)
    assert [t.get("reply_to") for t in operation(old, readings)["targets"] if "reply_to" in t] == [1]
    readings["fact"]["revision_scope"]["dependent_passages"] = [
        dict(reason="Depends on book.", anchors=[dict(utterance_index=2, quote="Эта книга важна.")])
    ]
    targets = operation(old, readings)["targets"]
    assert len([t for t in targets if t.get("utterance_index") == 2]) == 1
    assert not any(t.get("reply_to") == 1 for t in targets)
    old["utterances"][2]["speaker"] = "АННА"
    assert not any("reply_to" in t for t in operation(old, readings)["targets"])


def test_sequence_end_is_a_setup_and_does_not_open_new_boundaries():
    old = script("Начало.", "Полгода.", "Полгода? Почему?", "Так вышло.")
    readings = reviews_for(old, "Начало.")
    anchors = [dict(utterance_index=i, quote=u["text"]) for i, u in enumerate(old["utterances"][:2])]
    readings["fact"]["revision_scope"] = scope(
        "sequence", anchors, sequence_ranges=[dict(anchors=anchors, reason="Rebuild exchange.")]
    )
    selection = operation(old, readings)
    target = next(t for t in selection["targets"] if t.get("reply_to") == 1)
    assert not any(t.get("before_utterance_index") == 3 for t in selection["targets"])
    current, _, _ = script_revision.apply(
        selection,
        dict(
            edits=[dict(operation="delete", target_id=target["target_id"])],
            sequences=[dict(range_id="R1", utterances=script("Завод.", "Он закрылся.")["utterances"])],
            composition=dict(main_question="Q", listener_promise="P", route_summary="R", decisions=[]),
        ),
        script=old,
        composition=None,
        speakers=["ПАВЕЛ", "АННА"],
        expected_hash=digest(old),
    )
    assert current == script("Завод.", "Он закрылся.", "Почему?", "Так вышло.")


def test_recheck_requires_the_surviving_exchange_even_when_the_original_task_succeeded():
    old = script("Доклад оправдал Томсона.", "Хоть кого-то оправдали.")
    new = script("Репутация Томсона улучшилась.", "Хоть кого-то оправдали.")
    blocks, checks = compare_turns(old, new, dialogue=True)
    assert compare_turns(old, new) == (blocks, [])
    assert checks == [dict(id="J1", origin="dialogue", previous_range=[0, 1], current_range=[0, 1])]
    context = recheck_context()
    original = report(new, context=context)
    context["assignments"].extend(checks)
    with pytest.raises(ContractError, match="audit_assignments_incomplete"):
        validate(original, new, context, fact=False)
    resolved = report(new, context=context)
    validate(resolved, new, context, fact=False)
    resolved["assignment_results"][-1]["outcome"] = "no_longer_needed"
    with pytest.raises(ContractError, match="audit_dialogue_check_undecided"):
        validate(resolved, new, context, fact=False)
    bound = bind_assignments(schema("reader-review-1"), context, dialogue=True)
    assert bound["properties"]["assignment_results"]["minItems"] == 2
    assert bound["$defs"]["AssignmentResult"]["properties"]["assignment_id"]["enum"] == ["R1", "J1"]
    review = report(new, context=context, required=True, still_open=True)
    review["assignment_results"][0].update(outcome="achieved", followup_finding=None)
    review["late_findings"][0].update(reason_kind="introduced_or_regression", assignment_ids=["J1"])
    review["findings"][0]["anchors"] = [dict(utterance_index=1, quote=new["utterances"][1]["text"])]
    validate(review, new, context, fact=False)
    review["recommendation"] = "keep"
    with pytest.raises(ContractError, match="audit_open_assignment_optional"):
        validate(review, new, context, fact=False)


def test_checks_follow_actual_insertions_deletions_and_local_references_after_index_shifts():
    old = script("Начало.", "Убрали.", "Ответ.", "Дальше.", "Толстая книга. По этой книге.", "Конец.")
    new = deepcopy(old)
    del new["utterances"][1]
    new["utterances"][3]["text"] = "По этой книге."
    new["utterances"].append(dict(speaker="ПАВЕЛ", text="Добавили."))
    _, checks = compare_turns(old, new, dialogue=True)
    assert [(c["previous_range"], c["current_range"]) for c in checks] == [
        ([0, 2], [0, 1]),
        ([3, 5], [2, 4]),
        ([5, 5], [4, 5]),
    ]
    assert not compare_turns(old, old, dialogue=True)[1]


def test_rewrite_guidance_follows_the_actual_offer_even_with_the_same_pinned_forms():
    before = script("Work took six months.", "Six months?", "Yes.")
    readings = reviews_for(before, "six months")
    manifest = dict(revision_response_schemas=script_revision.schemas())

    def guidance(selection):
        return str(script_revision.bound_schema(manifest, selection))

    last = reviews_for(before, "Yes.", index=2)
    assert "reply_to" not in guidance(operation(before, last))
    assert "reply_to" in guidance(operation(before, readings))
    readings["fact"]["revision_scope"]["scale"] = "whole_episode"
    whole = guidance(operation(before, readings))
    assert "reply_to" not in whole and "shortfall" not in whole
    short = script_revision.operation(before, readings, 0, shortfall={"target_words": 100})
    assert "target_words" in guidance(short)


@pytest.mark.parametrize("sources", ["cards", "sources", "research"])
def test_only_dialogue_reviews_receive_exchange_instructions(sources):
    for role, marker in [
        ("reader-review", "revision_scope.dependent_passages"),
        ("fact-review", "revision_scope.dependent_passages"),
        ("fact-verification", "revision_scope.dependent_passages"),
        ("revision-verification", "every J check"),
    ]:
        if sources == "sources" and role != "fact-review":
            continue
        assert marker in load_role(role, "dialogue", sources=sources).body
        assert marker not in load_role(role, "solo", sources=sources).body
