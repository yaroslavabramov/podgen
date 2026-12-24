"""The first solo repair can spend time saved in one scene on another."""

from uuid import uuid4

import pytest
from jsonschema import Draft202012Validator

from podgen.domain.canonical import digest
from podgen.runtime.editorial import revision
from podgen.runtime.editorial.turns import request_payload
from podgen.runtime.evaluation.preview import preview_request
from podgen.runtime.models.messages_wire import messages_request
from podgen.writing import behavior
from tests.assignment_cases import audited_case
from tests.revision_cases import composition


@pytest.mark.parametrize("scale", ["local", "sequence", "whole_episode"])
@pytest.mark.parametrize("stage", ["revise-1", "revise-2"])
def test_solo_guidance_matches_the_offered_edits(stage, scale):
    materials, plan, script, reviews, profile = audited_case(scale)
    body = preview_request(
        uuid4(),
        stage,
        profile(stage),
        materials,
        draft=script,
        approved_plan=plan,
        reader_feedback=reviews["reader"],
        fact_feedback=reviews["fact"],
    )
    operation = request_payload(body)["revision_operation"]
    native = messages_request(body)
    instructions = native["system"]
    result = native["output_config"]["format"]["schema"]["properties"]["result"]["anyOf"][0]
    for field in ("replace_whole", "insert_before"):
        assert (field in instructions) == (field in operation)
    assert "shortfall" not in instructions
    assert ("estimated_word_target" in instructions) == (stage == "revise-1")
    tools = {tool["name"] for tool in native["tools"]}
    assert ("read_script" in instructions) == ("read_script" in tools) == ("version" in result["properties"])
    assert "range_id" not in instructions
    if scale == "sequence":
        assert "range_id" in result["properties"]["sequences"]["description"]


@pytest.mark.parametrize("scale", ["local", "sequence"])
def test_first_solo_edit_can_cut_and_develop_an_unmarked_scene_in_one_reply(scale):
    materials, _, script, reviews, profile = audited_case(scale)
    rows = script["utterances"]
    speaker = rows[0]["speaker"]
    rows.append(dict(speaker=speaker, text="They checked the map."))
    request = preview_request(
        uuid4(),
        "revise-1",
        profile("revise-1"),
        materials,
        draft=script,
        reader_feedback=reviews["reader"],
        fact_feedback=reviews["fact"],
    )
    operation = request_payload(request)["revision_operation"]
    assert "replace_whole" in request["instructions"] and "insert_before" in request["instructions"]
    assert "U3" in operation["replace_whole"] and "B3" in operation["insert_before"]
    added = dict(speaker=speaker, text="One address was missing.")
    edits = [
        dict(operation="insert", target_id="B3", utterances=[added]),
        dict(operation="replace", target_id="U3", text="They found it on an older map."),
    ]
    if scale == "sequence":
        assert "B1" not in operation["insert_before"] and "U1" not in operation["replace_whole"]
        sequence = dict(range_id=operation["sequences"][0]["range_id"], utterances=rows[1:2])
        wire = dict(edits=edits, sequences=[sequence], composition=composition())
        kept = rows[1:3]
    else:
        edits.append(dict(operation="delete", target_id=operation["targets"][0]["target_id"]))
        wire = dict(edits=edits, composition_update=None)
        kept = [dict(speaker=speaker, text="A second sentence."), *rows[1:3]]

    schema = Draft202012Validator(request["text"]["format"]["schema"])
    schema.validate(dict(result=wire))
    context = behavior.revision_context_for(materials.format)

    def apply(version, response):
        selection = revision.operation(script, reviews, version, revision_context_contract=context)
        return revision.apply(
            selection,
            response,
            script=script,
            composition=None,
            speakers=[speaker],
            expected_hash=digest(script),
        )[0]

    assert apply(0, wire)["utterances"] == [*kept, added, dict(speaker=speaker, text=edits[1]["text"])]
    with pytest.raises(ValueError, match="revision_target_not_offered"):
        apply(1, wire)
    deletion = dict(wire, edits=[dict(operation="delete", target_id="U3")])
    assert not schema.is_valid(dict(result=deletion))
    with pytest.raises(ValueError, match="revision_target_kind_mismatch"):
        apply(0, deletion)
