"""Bounded tokenization windows over exact document coordinates, with resumable batches."""

from typing import NamedTuple

from .chunks import spans


class Window(NamedTuple):
    cursor: int
    origin: int
    stop: int


def windows(length, profile, *, cursor=0):
    overlap = profile["tokenization_overlap_characters"]
    stride = profile["tokenization_characters"] - overlap
    while cursor < length:
        anchor = (cursor // stride) * stride
        stop = min(length, anchor + stride)
        yield Window(cursor, max(0, anchor - overlap), stop)
        cursor = stop


def prepare_window(bounds, window, network, profile):
    """Keep inference boundaries independent of how many windows share a read or a commit."""
    cursor, origin, stop = bounds
    batch_size = profile["index_batch_size"]
    ranges = [
        (origin + a, origin + b)
        for a, b in spans(window, network.offsets(window), profile["chunk_tokens"], profile["overlap_tokens"])
        if origin + b > cursor
    ]
    # The tokenizer may omit whitespace. Still advance across the full original window.
    for offset in range(0, len(ranges), batch_size):
        selected = ranges[offset : offset + batch_size]
        following = stop if offset + batch_size >= len(ranges) else selected[-1][1]
        yield selected, following, [window[a - origin : b - origin] for a, b in selected]
    if not ranges:
        yield [], stop, []


def prepared_batches(text, network, profile, *, cursor=0):
    for bounds in windows(len(text), profile, cursor=cursor):
        yield from prepare_window(bounds, text[bounds.origin : bounds.stop], network, profile)


def batches(text, network, profile, *, cursor=0):
    for ranges, following, _ in prepared_batches(text, network, profile, cursor=cursor):
        yield ranges, following
