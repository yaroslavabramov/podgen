"""Read exact mono PCM spans and concatenate complete sources in bounded blocks."""

import hashlib
import io
import wave
from contextlib import ExitStack, contextmanager

from podgen.domain.errors import ContractError


@contextmanager
def _open(source):
    try:
        with wave.open(source, "rb") as stream:
            params = (stream.getnchannels(), stream.getsampwidth(), stream.getframerate())
            frames = stream.getnframes()
            if params[0] != 1 or params[1] not in (2, 3, 4) or not frames:
                raise ContractError("assembly_invalid_pcm_frames")
            yield stream, params, frames
    except (wave.Error, EOFError) as error:
        raise ContractError("assembly_invalid_pcm_container") from error


def _read_frames(stream, count):
    data = stream.readframes(count)
    if len(data) != count * stream.getsampwidth():
        raise ContractError("assembly_invalid_pcm_frames")
    return data


def read(audio):
    with _open(io.BytesIO(audio)) as (stream, params, frames):
        return params, frames, _read_frames(stream, frames)


def view(audio):
    """Borrow the PCM payload from an immutable WAV, excluding RIFF metadata and padding."""
    with io.BytesIO(audio) as source, _open(source) as (stream, params, frames):
        # The WAV reader has consumed the data chunk header. Ask it to
        # validate the last complete frame before exposing a zero-copy span.
        start = source.tell()
        end = start + frames * params[1]
        if end > len(audio):
            raise ContractError("assembly_invalid_pcm_frames")
        stream.setpos(frames - 1)
        _read_frames(stream, 1)
        return params, frames, memoryview(audio)[start:end]


def layout(audio):
    return view(audio)[:2]


def matches(audio, params, frames, checksum):
    actual_params, actual_frames, pcm = view(audio)
    return actual_params == params and actual_frames == frames and hashlib.sha256(pcm).digest() == checksum


def _blocks(stream, frames):
    while frames:
        count = min(frames, 65536)
        yield _read_frames(stream, count)
        frames -= count


def concatenate(inputs):
    target, expected = io.BytesIO(), hashlib.sha256()
    mapping = []
    offset = 0
    with ExitStack() as stack:
        for audio in inputs:
            with _open(io.BytesIO(audio)) as (stream, params, frames):
                if not mapping:
                    first = params
                    output = stack.enter_context(wave.open(target, "wb"))
                    output.setparams((*first, 0, "NONE", "not compressed"))
                elif params != first:
                    raise ContractError("assembly_parts_pcm_format_mismatch")
                checksum = hashlib.sha256()
                for block in _blocks(stream, frames):
                    checksum.update(block)
                    expected.update(block)
                    output.writeframesraw(block)
                mapping.append(
                    dict(
                        source_start_frame=0,
                        source_end_frame=frames,
                        master_start_frame=offset,
                        master_end_frame=offset + frames,
                        source_audio_sha256=hashlib.sha256(audio).hexdigest(),
                        source_pcm_sha256=checksum.hexdigest(),
                    )
                )
                offset += frames
    if not mapping:
        raise ContractError("assembly_requires_audio_parts")
    data = target.getvalue()
    if not matches(data, first, offset, expected.digest()):
        raise ContractError("assembly_pcm_not_bit_identical")
    return data, dict(
        contract="exact-concatenated-pcm/1",
        sample_rate_hz=first[2],
        channels=first[0],
        sample_width_bytes=first[1],
        sample_frames=offset,
        pcm_sha256=expected.hexdigest(),
        parts=mapping,
        operations=["concatenate_full_parts"],
        cuts=False,
        crossfades=False,
        inserted_silence=False,
        tempo_changed=False,
    )
