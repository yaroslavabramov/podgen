import hashlib
import io
import struct
import tracemalloc
import wave

import pytest

from podgen.audio.assembly.pcm import view
from podgen.audio.editing import boundaries
from podgen.audio.editing.splice import splice
from podgen.domain.errors import ContractError


def wav(pcm, width, *, metadata=False):
    target = io.BytesIO()
    with wave.open(target, "wb") as output:
        output.setparams((1, width, 48000, 0, "NONE", "not compressed"))
        output.writeframes(pcm)
    data = target.getvalue()
    if not metadata:
        return data
    # Odd-sized RIFF chunks are padded. Neither the padding nor the trailing chunk is audio.
    chunk = b"JUNK" + struct.pack("<I", 3) + b"abc\0"
    body = data[8:36] + chunk + data[36:] + bytes(len(pcm) % 2) + chunk
    return b"RIFF" + struct.pack("<I", len(body)) + body


@pytest.mark.parametrize("width", [2, 3, 4])
def test_splice_borrows_pcm_and_verifies_only_complete_audio_frames(width):
    raw = (bytes(range(256)) * 513)[:131077] * width
    insert = bytes(range(7 * width))
    parent = wav(raw, width, metadata=True)
    edit = dict(
        proposal_id="repair", start_frame=65535, end_frame=65540, audio=wav(insert, width, metadata=True)
    )
    expected = raw[: 65535 * width] + insert + raw[65540 * width :]
    params, frames, pcm = view(parent)
    assert params == (1, width, 48000) and frames == 131077
    assert pcm.obj is parent and pcm == raw
    master, mapping, proof = splice(parent, [edit])
    assert master == wav(expected, width)
    assert [(r["master_start_frame"], r["master_end_frame"]) for r in mapping] == [
        (0, 65535),
        (65535, 65542),
        (65542, 131079),
    ]
    assert proof == dict(
        contract="exact-approved-range-splice/1",
        parent_pcm_sha256=hashlib.sha256(raw).hexdigest(),
        master_pcm_sha256=hashlib.sha256(expected).hexdigest(),
        unmodified_ranges_bit_identical=True,
        sample_frames=131079,
        sample_rate_hz=48000,
        fades=False,
        global_normalization=False,
    )


def test_splice_allocates_one_output_without_materializing_another_recording():
    frames = 2_000_000
    parent = wav(bytes(3 * frames), 3)
    edit = dict(proposal_id="repair", start_frame=950_000, end_frame=1_050_000, audio=wav(bytes(144_000), 3))
    tracing = tracemalloc.is_tracing()
    if not tracing:
        tracemalloc.start()
    try:
        tracemalloc.reset_peak()
        initial, _ = tracemalloc.get_traced_memory()
        master, _, _ = splice(parent, [edit])
        _, peak = tracemalloc.get_traced_memory()
    finally:
        if not tracing:
            tracemalloc.stop()
    # Leave room for BytesIO growth and bookkeeping, but never a second full copy.
    assert peak - initial < 1.5 * len(master)


def test_splice_rejects_truncated_overlapping_or_incompatible_audio():
    parent = wav(bytes(30), 3)
    edit = dict(proposal_id="repair", start_frame=1, end_frame=4, audio=wav(bytes(9), 3))
    with pytest.raises(ContractError, match="invalid_pcm_frames"):
        splice(parent[:-1], [edit])
    with pytest.raises(ContractError, match="invalid_pcm_frames"):
        splice(parent, [dict(edit, audio=edit["audio"][:-1])])
    for edits in [[edit, edit], [dict(edit, audio=wav(bytes(6), 2))]]:
        with pytest.raises(ContractError, match="overlap_or_format_mismatch"):
            splice(parent, edits)


def test_long_word_gap_has_bounded_decoding_and_deterministic_ties(monkeypatch):
    first, block = 17, 480
    frames = first + 100 * block + 5
    pcm = bytearray(b"\x00\x00\x80" * frames)
    for index in [65, 81]:
        start = first + index * block
        pcm[start * 3 : (start + block) * 3] = b"\xff\xff\xff" * block
        for point in [start + block // 2 - 1, start + block // 2 + 1]:
            pcm[point * 3 : (point + 1) * 3] = bytes(3)
    samples = boundaries.samples

    def bounded_samples(data, width):
        assert len(data) <= width * block
        return samples(data, width)

    monkeypatch.setattr(boundaries, "samples", bounded_samples)
    assert boundaries.gap_frame(memoryview(pcm), 3, 48000, first, frames, frames) == (
        first + 65 * block + block // 2 - 1,
        "minimum_energy_in_recognizer_word_gap",
    )
