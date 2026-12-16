"""Lossless ASR transport and exact-frame review excerpts, without VAD or tempo changes."""

import hashlib
import io
import os
import tempfile
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from podgen.domain.errors import ContractError

from .processing import probe, run


def _digest(stream):
    checksum, size = hashlib.sha256(), 0
    while block := stream.read(1024 * 1024):
        checksum.update(block)
        size += len(block)
    return checksum.hexdigest(), size


def _pcm_identity(path):
    """Drain FFmpeg while its process still has the normal timeout and error handling."""
    args = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        "-i",
        str(path),
        "-map",
        "0:a:0",
        "-f",
        "s32le",
        "-",
    ]
    with ThreadPoolExecutor(max_workers=1) as reader:
        read_fd, write_fd = os.pipe()
        with open(read_fd, "rb") as stream:
            with open(write_fd, "wb") as output:
                pending = reader.submit(_digest, stream)
                run(args, stdout=output)
            return pending.result()


def lossless_flac(audio):
    with tempfile.TemporaryDirectory(prefix="podgen-asr-") as folder:
        source, target = Path(folder) / "source.wav", Path(folder) / "transport.flac"
        source.write_bytes(audio)
        info = probe(source)
        if info["codec_name"] not in ("pcm_s16le", "pcm_s24le", "pcm_s32le") or int(info["channels"]) != 1:
            raise ContractError("recognition_requires_single_narrator_pcm")
        original, length = _pcm_identity(source)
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
                "-c:a",
                "flac",
                "-sample_fmt",
                "s32",
                str(target),
            ]
        )
        decoded, decoded_length = _pcm_identity(target)
        if not length or length % 4 or length != decoded_length or original != decoded:
            raise ContractError("recognition_transport_changed_pcm")
        output_info = probe(target)
        rate = int(info["sample_rate"])
        if int(output_info["sample_rate"]) != rate or int(output_info["channels"]) != 1:
            raise ContractError("recognition_transport_changed_format")
        transport = target.read_bytes()
        return transport, dict(
            contract="recognition-lossless-transport/1",
            sample_rate_hz=rate,
            sample_frames=length // 4,
            channels=1,
            source_audio_sha256=hashlib.sha256(audio).hexdigest(),
            transport_sha256=hashlib.sha256(transport).hexdigest(),
            original_pcm_sha256=original,
            transport_decoded_pcm_sha256=decoded,
            pcm_bit_identical=True,
            submitted_range=dict(start_frame=0, end_frame=length // 4),
        )


def clip(audio, start, end):
    with wave.open(io.BytesIO(audio), "rb") as source:
        if not 0 <= start < end <= source.getnframes():
            raise ContractError("fidelity_clip_outside_audio")
        source.setpos(start)
        pcm = source.readframes(end - start)
        width, channels, rate = source.getsampwidth(), source.getnchannels(), source.getframerate()
    if len(pcm) != (end - start) * width * channels:
        raise ContractError("fidelity_clip_truncated")
    target = io.BytesIO()
    with wave.open(target, "wb") as output:
        output.setparams((channels, width, rate, 0, "NONE", "not compressed"))
        output.writeframes(pcm)
    return target.getvalue(), dict(
        start_frame=start,
        end_frame=end,
        sample_frames=end - start,
        sample_rate_hz=rate,
        pcm_sha256=hashlib.sha256(pcm).hexdigest(),
        extraction="exact_pcm_frames",
    )
