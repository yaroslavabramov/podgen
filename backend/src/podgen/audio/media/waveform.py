"""Versioned RMS metadata for an exact PCM master, computed before publication."""

import io
import wave
from pathlib import Path

import numpy as np

from podgen.domain.errors import ContractError

ALGORITHM = "pcm-rms-256/1"


def waveform(path):
    with wave.open(str(path) if isinstance(path, Path) else path, "rb") as pcm:
        width, channels, rate, frames = (
            pcm.getsampwidth(),
            pcm.getnchannels(),
            pcm.getframerate(),
            pcm.getnframes(),
        )
        if width not in (1, 2, 3, 4) or not frames or not rate:
            raise ContractError("unsupported_waveform_pcm")
        peaks = []
        for index in range(256):
            count = (index + 1) * frames // 256 - index * frames // 256
            total, samples_count = 0.0, 0
            while count:
                chunk = min(count, 65536)
                raw = pcm.readframes(chunk)
                if len(raw) != chunk * width * channels:
                    raise ContractError("blob_integrity_error")
                if width == 3:
                    b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
                    samples = b[:, 0] | b[:, 1] << 8 | b[:, 2] << 16
                    samples = (samples ^ 0x800000) - 0x800000
                elif width == 1:
                    samples = np.frombuffer(raw, dtype=np.uint8).astype(np.int16) - 128
                else:
                    samples = np.frombuffer(raw, dtype=f"<i{width}")
                floating = samples.astype(np.float64)
                total += float(np.sum(floating * floating))
                samples_count += samples.size
                count -= chunk
            peaks.append(float(np.sqrt(total / samples_count)) if samples_count else 0)
        largest = max(peaks) or 1
        return dict(duration=frames / rate, sample_rate=rate, peaks=[round(p / largest, 5) for p in peaks])


def metadata(master: bytes):
    with io.BytesIO(master) as source:
        return dict(algorithm=ALGORITHM, **waveform(source))
