"""Minimum speech spacing at synthesis boundaries, measured on both original edges."""

import re
from itertools import pairwise
from typing import Literal

import numpy as np

from podgen.audio.media.samples import samples
from podgen.domain.errors import ContractError

VERSION = "speech-pauses/1"
Policy = Literal["speech-pauses/1"]
_SENTENCE_END = re.compile(r"""[.!?…。！？]["'»”’）)\]]*\s*$""")


def targets(utterances):
    """Each part contains its own ordered, possibly partial, spoken utterances."""
    return [_target(left[-1], right[0]) for left, right in pairwise(utterances)]


def _target(left, right):
    if left["speaker"] != right["speaker"]:
        return 220
    text = left["text"]
    if left["utterance_id"] != right["utterance_id"] or text.rstrip(" \t").endswith("\n"):
        return 500
    # An oversized turn can also have been split at a word or character limit.
    return 380 if _SENTENCE_END.search(text) else 0


def _quiet(edge, width, rate, *, reverse):
    """Count contiguous quiet 10 ms windows from a cut, ignoring pauses further in."""
    block = max(1, round(rate / 100))
    signal = samples(edge, width)
    if reverse:
        signal = signal[::-1]
    windows = signal[: len(signal) // block * block].reshape(-1, block)
    threshold = (1 << (8 * width - 1)) * 10 ** (-46 / 20)
    active = np.flatnonzero(np.mean(windows**2, axis=1) > threshold**2)
    return int(active[0]) * block if active.size else len(signal)


def _padding(tail, head, width, rate, target_ms):
    target = round(rate * target_ms / 1000)
    left = _quiet(tail, width, rate, reverse=True)
    right = _quiet(head, width, rate, reverse=False)
    extra = max(0, target - left - right)
    # Bridge nonzero endpoints to silence within the padding. Source samples stay intact.
    ramp = min(round(rate / 1000), extra // 2)

    def bridge(frame, steps):
        value = int.from_bytes(frame, "little", signed=True)
        return b"".join(round(value * i / (ramp + 1)).to_bytes(width, "little", signed=True) for i in steps)

    data = (
        bridge(tail[-width:], range(ramp, 0, -1))
        + bytes((extra - 2 * ramp) * width)
        + bridge(head[:width], range(1, ramp + 1))
    )
    return data, dict(
        target_frames=target,
        trailing_quiet_frames=left,
        leading_quiet_frames=right,
        inserted_frames=extra,
        ramp_frames_per_side=ramp,
    )


class Spacing:
    """Keep at most the requested tail of the previous part during assembly."""

    def __init__(self, targets_ms):
        self.targets = targets_ms
        self.tail = b""
        self.joins = []

    def before_part(self, index, span, width, rate):
        if index > len(self.targets):
            raise ContractError("assembly_pause_count_mismatch")
        gap = b""
        if index:
            ms = self.targets[index - 1]
            head = span[: round(rate * ms / 1000) * width]
            gap, info = _padding(self.tail, head, width, rate, ms)
            self.joins.append(info)
        if index < len(self.targets):
            size = round(rate * self.targets[index] / 1000) * width
            self.tail = bytes(span[-size:]) if size else b""
        return gap

    def proof(self):
        if len(self.joins) != len(self.targets):
            raise ContractError("assembly_pause_count_mismatch")
        return dict(
            contract="spaced-speech-pcm/1",
            operations=["space_full_parts"],
            inserted_silence=any(item["inserted_frames"] for item in self.joins),
            joins=self.joins,
        )
