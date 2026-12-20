from copy import deepcopy

import pytest

from podgen.writing.revision.contracts import SequenceRevision, TargetedRevision
from podgen.writing.roles import WriteOutput
from podgen.writing.speaker_schema import bind_script_speakers


@pytest.mark.parametrize("model", [WriteOutput, TargetedRevision, SequenceRevision])
@pytest.mark.parametrize("labels", [("РАССКАЗЧИК",), ("Нина", "Илья")])
def test_wire_offers_only_exact_assigned_speakers_without_modifying_shared_schema(model, labels):
    schema = model.model_json_schema()
    original = deepcopy(schema)
    bound = bind_script_speakers(schema, labels)
    assert schema == original
    assert bound["$defs"]["WriteUtterance"]["properties"]["speaker"]["enum"] == list(labels)
    assert (
        bound["$defs"]["WriteUtterance"]["properties"]["text"]
        == original["$defs"]["WriteUtterance"]["properties"]["text"]
    )
    assert bind_script_speakers(schema, ()) == original


@pytest.mark.parametrize("speakers", [("Narrator",), ("A", "B")])
def test_full_revisions_offer_only_assigned_speakers_for_insertion(speakers):
    from podgen.writing.revision.contracts import StructuralRevision
    from podgen.writing.revision.tools import definitions

    assert "script" not in StructuralRevision.model_json_schema()["properties"]
    insert = next(t for t in definitions(speakers) if t["name"] == "insert_text")
    row = insert["parameters"]["properties"]["utterances"]["items"]
    assert row["properties"]["speaker"]["enum"] == list(speakers)
