"""Choose an exact frame inside a recognizer's inter-word gap, never a proportional word time."""

import numpy as np

from podgen.audio.media.samples import samples


def gap_frame(pcm, width, rate, left_end, right_start, frames):
    first, last = max(0, left_end), min(frames, right_start)
    if first >= last:
        return max(0, min(frames, right_start)), "recognizer_word_boundary_no_verified_pause"

    # A recognizer may leave a long gap. Decode one 10 ms window at a time,
    # retaining the original non-overlapping windows and first-minimum tie rule.
    def window(start, stop):
        return samples(pcm[start * width : stop * width], width)

    block = max(1, min(last - first, round(rate * 0.01)))
    starts = range(first, last - block + 1, block)
    offset = min(starts, key=lambda i: float(np.mean(np.square(window(i, i + block)))))
    midpoint = offset + block // 2
    radius = max(1, rate // 500)
    low, high = max(offset, midpoint - radius), min(last, midpoint + radius + 1)
    nearby = window(low, high)
    point = min(range(low, high), key=lambda i: (abs(nearby[i - low]), abs(i - midpoint)))
    return point, "minimum_energy_in_recognizer_word_gap"
