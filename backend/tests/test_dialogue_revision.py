"""Dialogue edits can reach the whole conversation. Both reviewers inspect the resulting changes."""

from copy import deepcopy
from dataclasses import replace
from uuid import uuid4

import pytest
from jsonschema import Draft202012Validator

import podgen.runtime.editorial.revision as script_revision
from podgen.domain.canonical import digest
from podgen.domain.errors import ContractError
from podgen.runtime.editorial.turns import request_payload
from podgen.runtime.evaluation.preview import preview_request
from podgen.runtime.models.messages_wire import messages_request
from podgen.writing.author_reply import wire_schema
from podgen.writing.prompts import load_role
from podgen.writing.reading_audit.recheck_changes import comparison
from podgen.writing.reading_audit.registry import schema
from podgen.writing.reading_audit.validation import validate
from podgen.writing.revision.context import DIALOGUE_VERSION
from podgen.writing.revision.document import ScriptDocument
from podgen.writing.revision.verification import bind_assignments, compare_turns
from tests.assignment_cases import audited_case
from tests.reading_audit_cases import recheck_context, report
from tests.revision_cases import reviews_for
from tests.source_excerpt_cases import release


def script(*texts):
    return dict(utterances=[dict(speaker=("ПАВЕЛ", "АННА")[i % 2], text=t) for i, t in enumerate(texts)])


def apply(before, readings, wire, document, version=0):
    selection = script_revision.operation(
        before, readings, version, revision_context_contract=DIALOGUE_VERSION
    )
    return script_revision.apply(
        selection,
        wire,
        script=before,
        composition=None,
        speakers={row["speaker"] for row in before["utterances"]},
        expected_hash=digest(before),
        document=document,
    )[0]


@pytest.mark.parametrize("version", [0, 1, 2])
def test_author_can_fix_the_rest_of_a_turn_and_a_distant_reply(version):
    before = script(
        "Six months. They kept it going for half a year.", "Who paid?", "The town.", "All six months?"
    )
    readings = reviews_for(before, "Six months.")
    doc = ScriptDocument(before)
    for index, (name, args) in enumerate(
        [
            ("delete_text", dict(index=0, quote="Six months.")),
            ("delete_text", dict(index=0, quote=" for half a year")),
            (
                "replace_text",
                dict(index=3, quote="All six months?", replacement="The town paid for everything?"),
            ),
        ]
    ):
        assert "error" not in doc.execute(name, args, call_index=index)
    current = apply(before, readings, dict(version=3, composition_update=None), doc, version)
    assert current == script("They kept it going.", "Who paid?", "The town.", "The town paid for everything?")
    _, checks = compare_turns(before, current, dialogue=True)
    assert [c["current_range"] for c in checks] == [[0, 1], [2, 3]]
    changes, _ = comparison(before, current)
    assert [c["before"][0]["index"] for c in changes] == [0, 3]


@pytest.mark.parametrize("scale", ["local", "sequence", "whole_episode"])
def test_dialogue_request_matches_the_operations_the_product_applies(scale, monkeypatch):
    materials, plan, before, readings, profile = audited_case(scale)
    original = materials.packet.assignment
    other = original.speakers[0].model_copy(update={"label": "Listener"})
    assignment = original.model_copy(update=dict(format="dialogue", speakers=[*original.speakers, other]))
    materials = replace(materials, packet=materials.packet.model_copy(update=dict(assignment=assignment)))
    rows = before["utterances"]
    rows[1]["speaker"] = other.label
    rows.append(dict(speaker=other.label, text="Later reference."))
    readings["reader"]["revision_scope"]["dependent_passages"] = [
        dict(
            anchors=[dict(utterance_index=3, quote="Later reference.")],
            reason="Refers to the original claim.",
        )
    ]
    body = preview_request(
        uuid4(),
        "revise-1",
        profile("revise-1"),
        materials,
        draft=before,
        approved_plan=plan,
        reader_feedback=readings["reader"],
        fact_feedback=readings["fact"],
    )
    operation = request_payload(body)["revision_operation"]
    assert ("accepted_plan" in request_payload(body)) == (scale == "whole_episode")
    if scale == "sequence":
        (scene,) = operation["sequences"]
        assert (scene["first_utterance_index"], scene["last_utterance_index"]) == (0, 1)
    assert operation["dependent_passages"][0]["reason"] == "Refers to the original claim."
    _, _, _, manifest = release(monkeypatch, materials, profile)
    assert operation["mode"] == "document"
    assert (
        operation["scope"]
        == {"local": "targeted", "sequence": "sequence", "whole_episode": "structural"}[scale]
    )
    pinned = manifest["revision_response_schemas"]["structural"]
    assert wire_schema(pinned, speaker_labels=materials.speaker_labels) == body["text"]["format"]["schema"]
    native = messages_request(body)
    tools = {t["name"]: t["input_schema"] for t in native["tools"]}
    assert {"replace_text", "delete_text", "insert_text", "move_text", "read_script"} <= tools.keys()
    doc = ScriptDocument(before)
    for index, (name, args) in enumerate(
        [
            ("replace_text", dict(index=0, quote="First", replacement="Revised")),
            ("delete_text", dict(index=2, quote=None)),
            ("replace_text", dict(index=3, quote=None, replacement="Really?")),
        ]
    ):
        Draft202012Validator(tools[name]).validate(args)
        assert "error" not in doc.execute(name, args, call_index=index)
    wire = dict(version=3, composition_update=None)
    Draft202012Validator(body["text"]["format"]["schema"]).validate(dict(result=wire))
    opening = dict(rows[0], text="Revised observation. A second sentence.")
    assert apply(before, readings, wire, doc)["utterances"] == [
        opening,
        rows[1],
        dict(rows[3], text="Really?"),
    ]
    with pytest.raises(ValueError, match="version_mismatch"):
        apply(before, readings, dict(wire, version=2), doc)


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


def test_only_dialogue_reviews_receive_exchange_instructions():
    for role, marker in [
        ("reader-review", "revision_scope.dependent_passages"),
        ("fact-review", "revision_scope.dependent_passages"),
        ("fact-verification", "revision_scope.dependent_passages"),
        ("revision-verification", "every J check"),
    ]:
        assert marker in load_role(role, "dialogue").body
        assert marker not in load_role(role, "solo").body
