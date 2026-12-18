"""Speech joins count only the quiet sound adjacent to a real boundary."""

import io
import wave

import pytest

from podgen.audio.assembly.maps import final_master_map, recognition_ranges
from podgen.audio.assembly.pauses import targets
from podgen.audio.assembly.pcm import concatenate, read
from podgen.domain.errors import ContractError


def part(width, leading=0, trailing=0):
    target = io.BytesIO()
    with wave.open(target, "wb") as writer:
        writer.setparams((1, width, 24000, 0, "NONE", "not compressed"))
        sound = (-(1 << (8 * width - 4))).to_bytes(width, "little", signed=True) * 2400
        writer.writeframes(bytes(leading * 24 * width) + sound + bytes(trailing * 24 * width))
    return target.getvalue()


def test_pause_depends_on_spoken_boundary_even_within_one_long_turn():
    parts = [
        [dict(utterance_id=i, speaker=speaker, text=text)]
        for i, speaker, text in [
            (1, "A", "Start of "),
            (1, "A", "a sent"),
            (1, "A", "ence!” "),
            (1, "A", "Another.\n\n"),
            (1, "A", "A paragraph."),
            (2, "A", "A new one."),
            (3, "B", "Yes."),
        ]
    ]
    assert targets(parts) == [0, 0, 380, 500, 500, 220]


@pytest.mark.parametrize("width", [2, 3, 4])
def test_speech_pause_preserves_each_sample_and_maps_only_real_audio(width):
    parts = [part(width, trailing=100), part(width, leading=80, trailing=300), part(width, leading=230)]
    master, proof = concatenate(iter(parts), pause_targets_ms=[500, 500])
    _, frames, pcm = read(master)
    assert [x["inserted_frames"] for x in proof["joins"]] == [320 * 24, 0]
    spans = proof["parts"]
    for span, original in zip(spans, parts, strict=True):
        assert pcm[span["master_start_frame"] * width : span["master_end_frame"] * width] == read(original)[2]
    assert spans[0]["master_start_frame"] == 0 and spans[-1]["master_end_frame"] == frames
    converted = final_master_map(spans, 24000, 48000, frames * 2)
    assert converted[1]["master_start_frame"] - converted[0]["master_end_frame"] == 320 * 48
    assert converted[1]["master_end_frame"] == converted[2]["master_start_frame"]
    mid = converted[0]["master_end_frame"] + 160 * 48
    last = converted[1]["master_end_frame"]
    assert list(recognition_ranges(converted)) == [(0, mid), (mid, last), (last, frames * 2)]


def test_active_edges_are_bridged_inside_padding_only_and_mid_word_splits_are_exact():
    original = part(2)
    native = read(original)[2]
    master, proof = concatenate([original] * 3, pause_targets_ms=[0, 380])
    _, _, pcm = read(master)
    assert pcm.startswith(native * 2) and pcm.endswith(native)
    gap = pcm[2 * len(native) : -len(native)]
    assert len(gap) == 380 * 24 * 2
    assert gap[48:-48] == bytes(len(gap) - 96)
    assert gap[:2] == gap[-2:] != bytes(2)
    assert proof["joins"][1]["ramp_frames_per_side"] == 24
    for bad in ([], [500, 500]):
        with pytest.raises(ContractError, match="assembly_pause_count_mismatch"):
            concatenate([original, original], pause_targets_ms=bad)
