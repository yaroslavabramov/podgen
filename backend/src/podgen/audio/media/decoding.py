"""Decode provider audio and inspect all decoded frames in bounded blocks."""

import hashlib
import io
import tempfile
import wave
from pathlib import Path

import numpy as np

from podgen.domain.errors import ContractError

from .ffmpeg import VERSION, measure, probe, run


def wav_pcm16(data, rate):
    if len(data) % 2:
        raise ContractError("truncated_pcm16_response")
    target = io.BytesIO()
    with wave.open(target, "wb") as output:
        output.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        output.writeframes(data)
    return target.getvalue()


def _pcm_counts(path, channels, rate, positive_limit, *, expected_pcm=None):
    with wave.open(str(path), "rb") as stream:
        if (stream.getnchannels(), stream.getsampwidth(), stream.getframerate()) != (channels, 4, rate):
            raise ContractError("audio_invalid_decoded_frames")
        checksum = hashlib.sha256() if expected_pcm is not None else None
        frames = full_scale = 0
        while raw := stream.readframes(65536):
            count, partial = divmod(len(raw), 4 * channels)
            if partial:
                raise ContractError("audio_invalid_decoded_frames")
            if checksum is not None:
                checksum.update(raw)
            samples = np.frombuffer(raw, dtype="<i4")
            full_scale += int(np.count_nonzero((samples >= positive_limit) | (samples == -2147483648)))
            frames += count
        if not frames or frames != stream.getnframes():
            raise ContractError("audio_invalid_decoded_frames")
        if checksum is not None and checksum.hexdigest() != expected_pcm:
            raise ContractError("assembly_full_decode_changed_pcm")
        return frames, full_scale


def decode(audio):
    source = wav_pcm16(audio.audio, audio.sample_rate_hz) if audio.encoding == "pcm_s16le" else audio.audio
    with tempfile.TemporaryDirectory(prefix="podgen-decode-") as folder:
        path = Path(folder) / "provider.audio"
        path.write_bytes(source)
        decoded = Path(folder) / "decoded.wav"
        report = inspect_decode(path, decoded, audio.sample_rate_hz)
        return decoded.read_bytes(), report


def inspect_decode(path, decoded, rate, *, expected_pcm=None):
    """Fully decode a file and measure it without retaining a second in-memory recording."""
    info = probe(path)
    if info["codec_name"] not in ("pcm_s16le", "pcm_s24le", "pcm_s32le", "flac"):
        raise ContractError("provider_audio_is_not_supported_lossless_pcm")
    if int(info["sample_rate"]) != rate:
        raise ContractError("provider_audio_sample_rate_mismatch")
    run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-i",
            str(path),
            "-map_metadata",
            "-1",
            "-c:a",
            "pcm_s32le",
            str(decoded),
        ]
    )
    channels = int(info["channels"])
    bits = next(
        (
            int(info[k])
            for k in ("bits_per_raw_sample", "bits_per_sample")
            if str(info.get(k, "")).isdigit() and int(info[k]) > 0
        ),
        0,
    )
    if bits not in (16, 24, 32):
        raise ContractError("unsupported_source_pcm_precision")
    positive_limit = ((1 << (bits - 1)) - 1) << (32 - bits)
    try:
        frames, full_scale = _pcm_counts(decoded, channels, rate, positive_limit, expected_pcm=expected_pcm)
    except (wave.Error, EOFError) as exc:
        raise ContractError("audio_invalid_decoded_frames") from exc
    metrics = measure(decoded)
    return dict(
        contract=VERSION,
        source_codec=info["codec_name"],
        sample_rate_hz=rate,
        channels=channels,
        sample_frames=frames,
        duration_seconds=frames / rate,
        full_decode=True,
        source_bits_per_sample=bits,
        full_scale_samples=full_scale,
        integrated_lufs=float(metrics["input_i"]),
        true_peak_dbtp=float(metrics["input_tp"]),
        loudness_range_lu=float(metrics["input_lra"]),
    )
