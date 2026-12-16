"""Calibrated mono playback and full-episode mastering."""

import math
import tempfile
from contextlib import contextmanager
from pathlib import Path

from podgen.domain.errors import ContractError

from .decoding import decode as decode
from .decoding import inspect_decode
from .decoding import wav_pcm16 as wav_pcm16
from .ffmpeg import VERSION, measure, run
from .ffmpeg import probe as probe
from .ffmpeg import tools as tools


@contextmanager
def _playback_source(decoded):
    with tempfile.TemporaryDirectory(prefix="podgen-listening-") as folder:
        source = Path(folder) / "source.wav"
        source.write_bytes(decoded)
        converted = Path(folder) / "mono.wav"
        run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-xerror",
                "-i",
                str(source),
                "-map_metadata",
                "-1",
                "-ac",
                "1",
                "-ar",
                "48000",
                "-c:a",
                "pcm_s32le",
                str(converted),
            ]
        )
        source.unlink()
        measured = measure(converted)
        yield converted, measured


def playback_input(decoded):
    with _playback_source(decoded) as (converted, measured):
        return converted.read_bytes(), measured


def _apply_gain(converted, measured, target_lufs, true_peak):
    gain = target_lufs - float(measured["input_i"])
    if float(measured["input_tp"]) + gain > true_peak + 0.05:
        raise ContractError("audio_linear_normalization_exceeds_true_peak")
    target = converted.parent / "blind.wav"
    run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-i",
            str(converted),
            "-map_metadata",
            "-1",
            "-af",
            f"volume={gain}dB",
            "-ar",
            "48000",
            "-c:a",
            "pcm_s24le",
            str(target),
        ]
    )
    converted.unlink()
    return target, gain


def _normalization(target_lufs, true_peak, gain, loudness, peak):
    if abs(loudness - target_lufs) > 0.5 or peak > true_peak + 0.2:
        raise ContractError("audio_loudness_target_not_met")
    report = dict(
        contract=VERSION,
        target_lufs=target_lufs,
        target_true_peak_dbtp=true_peak,
        integrated_lufs=loudness,
        true_peak_dbtp=peak,
        normalization_type="linear",
        applied_gain_db=gain,
        sample_rate_hz=48000,
        channels=1,
        codec="pcm_s24le",
    )
    return report


def normalize(decoded, target_lufs, true_peak):
    with _playback_source(decoded) as (converted, measured):
        target, gain = _apply_gain(converted, measured, target_lufs, true_peak)
        final = measure(target)
        return target.read_bytes(), _normalization(
            target_lufs, true_peak, gain, float(final["input_i"]), float(final["input_tp"])
        )


def inspect_master(master, rate, *, expected_pcm=None):
    """Fully inspect a WAV without loading the decoded 32-bit recording into memory."""
    with tempfile.TemporaryDirectory(prefix="podgen-assembly-") as folder:
        source = Path(folder) / "assembly.wav"
        source.write_bytes(master)
        return inspect_decode(source, Path(folder) / "decoded.wav", rate, expected_pcm=expected_pcm)


def verify_assembly(master, proof):
    metrics = inspect_master(master, proof["sample_rate_hz"], expected_pcm=proof["pcm_sha256"])
    if metrics["sample_frames"] != proof["sample_frames"]:
        raise ContractError("assembly_full_decode_changed_pcm")
    return metrics


def master_playback(decoded, preferred_lufs, true_peak, headroom):
    with _playback_source(decoded) as (converted, measured):
        ceiling = float(measured["input_i"]) + true_peak - float(measured["input_tp"]) - headroom
        target_lufs = math.floor(min(preferred_lufs, ceiling) * 10) / 10
        target, gain = _apply_gain(converted, measured, target_lufs, true_peak)
        metrics = inspect_decode(target, target.parent / "decoded.wav", 48000)
        playback = target.read_bytes()
    normalization = _normalization(
        target_lufs, true_peak, gain, metrics["integrated_lufs"], metrics["true_peak_dbtp"]
    )
    return playback, normalization, metrics
