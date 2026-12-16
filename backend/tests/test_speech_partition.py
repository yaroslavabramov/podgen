"""Use the actual wire converters to check character and utterance boundaries."""

from uuid import uuid4

import pytest

from podgen.audio.synthesis.contracts import SynthesisInput
from podgen.audio.synthesis.registry import adapter
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import ContractError
from podgen.episodes.production.speech_parts import VERSION, limits_for, partition
from tests.audio_cases import profile


@pytest.mark.parametrize(
    ("name", "texts", "operator_limit", "sizes"),
    [
        ("elevenlabs", ["a" * 2000, "b"], 6000, [2000, 1]),
        ("elevenlabs", ["a" * 2001, "b"], 6000, [2000, 2]),
        ("elevenlabs", ["a" * 599], 256, [256, 256, 87]),
        ("inworld", ["x" * 1999 + "🚀Z"], 6000, [1999, 2]),
        ("inworld", ["🚀" * 1000, "x"], 6000, [1000, 1]),
        ("inworld", ["x"] * 101, 6000, [100, 1]),
        ("minimax", ["a" * 4999, "b" * 4999, "c"], 12000, [9998, 1]),
        ("minimax", ["a" * 10000], 12000, [9999, 1]),
        ("fish", ["a" * 5300, "b"], 6000, [5301]),
        ("gemini", ["a" * 5300, "b"], 6000, [5301]),
    ],
)
def test_each_part_is_deliverable_and_all_source_offsets_are_exact(name, texts, operator_limit, sizes):
    script = dict(utterances=[dict(speaker="A", text=text) for text in texts])
    ref = RuntimeRef(record_kind="tool_execution", record_id=uuid4())
    parts = partition(script, ref, operator_limit, limits=limits_for(name, VERSION))
    actual, offsets = [], [0] * len(texts)
    for part in parts:
        rows = []
        for piece in part.selections:
            i, start, end = piece.utterance_index, piece.start_char, piece.end_char
            assert start == offsets[i]
            offsets[i] = end
            rows.append(dict(utterance_id=uuid4(), speaker="A", text=texts[i][start:end]))
        actual.append(sum(len(row["text"]) for row in rows))
        adapter(name).prepare(profile(name), SynthesisInput(utterances=rows))
    assert actual == sizes
    assert offsets == list(map(len, texts))


def test_saved_partition_does_not_inherit_new_provider_limits():
    ref = RuntimeRef(record_kind="tool_execution", record_id=uuid4())
    script = dict(utterances=[dict(speaker="A", text="x" * 2500)])
    saved = partition(script, ref, 6000, limits=limits_for("elevenlabs", None))
    assert len(saved) == 1 and saved[0].selections[0].end_char == 2500
    with pytest.raises(ContractError, match="unsupported_audio_partition"):
        limits_for("elevenlabs", "unknown")
