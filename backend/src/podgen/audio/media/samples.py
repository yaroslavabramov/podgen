"""Decode signed little-endian mono PCM spans for local measurements."""

import numpy as np


def samples(pcm, width):
    if width == 1:
        return np.frombuffer(pcm, dtype=np.uint8).astype(np.float64) - 128
    if width in (2, 4):
        return np.frombuffer(pcm, dtype="<i2" if width == 2 else "<i4").astype(np.float64)
    data = np.frombuffer(pcm, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
    values = data[:, 0] | data[:, 1] << 8 | data[:, 2] << 16
    return ((values ^ 0x800000) - 0x800000).astype(np.float64)
