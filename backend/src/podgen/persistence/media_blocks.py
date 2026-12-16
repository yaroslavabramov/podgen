"""Immutable audio block checksums, derived from the same verified bytes as BlobRef."""

import hashlib
from contextlib import closing

from podgen.domain.errors import ContractError

BLOCK_BYTES = 256 * 1024
DIGEST_BYTES = hashlib.sha256().digest_size


class BlockDigests:
    def __init__(self):
        self.completed = bytearray()
        self.partial = hashlib.sha256()
        self.used = 0

    def update(self, data):
        view = memoryview(data)
        while view:
            count = min(len(view), BLOCK_BYTES - self.used)
            self.partial.update(view[:count])
            self.used += count
            view = view[count:]
            if self.used == BLOCK_BYTES:
                self.completed.extend(self.partial.digest())
                self.partial = hashlib.sha256()
                self.used = 0

    def digest(self):
        return bytes(self.completed) + (self.partial.digest() if self.used else b"")


# Read contiguous ranges in batches, while verifying every complete block.
# A small seek reads at most one additional block on either edge.
BATCH_BYTES = 16 * BLOCK_BYTES


def _read_exact(source, length):
    data = source.read(length)
    if len(data) == length:
        return data
    remainder = bytearray(data)
    while len(remainder) < length:
        part = source.read(length - len(remainder))
        if not part:
            raise ContractError("blob_integrity_error")
        remainder.extend(part)
    if len(remainder) != length:
        raise ContractError("blob_integrity_error")
    return bytes(remainder)


def verified_range(store, project, ref, hashes, start, stop):
    """Yield verified bytes for the half-open interval [start, stop). No SQL here."""
    if not 0 <= start < stop <= ref.byte_length:
        raise ContractError("invalid_media_range")
    first = start // BLOCK_BYTES * BLOCK_BYTES
    last = min(ref.byte_length, ((stop + BLOCK_BYTES - 1) // BLOCK_BYTES) * BLOCK_BYTES)
    with store.open_range(project, ref, first, last) as source:
        for offset in range(first, last, BATCH_BYTES):
            end = min(offset + BATCH_BYTES, last)
            body = _read_exact(source, end - offset)
            for pos in range(0, len(body), BLOCK_BYTES):
                index = (offset + pos) // BLOCK_BYTES * DIGEST_BYTES
                expected = hashes[index : index + DIGEST_BYTES]
                if hashlib.sha256(memoryview(body)[pos : pos + BLOCK_BYTES]).digest() != expected:
                    raise ContractError("blob_integrity_error")
            yield body[max(0, start - offset) : min(end, stop) - offset]


def _groups(spans, size):
    """Group adjacent parts only where their physical checksum blocks overlap."""
    groups = []
    previous = 0
    for index, (start, stop) in enumerate(spans):
        if not previous <= start < stop <= size:
            raise ContractError("invalid_media_range")
        if groups and (previous - 1) // BLOCK_BYTES == start // BLOCK_BYTES:
            groups[-1] = (groups[-1][0], index)
        else:
            groups.append((index, index))
        previous = stop
    return groups


def verified_ranges(store, project, ref, hashes, spans):
    """Yield (part, offset, data) for sorted, disjoint half-open spans.

    Split each verified batch back into the requested slices before reading
    another. A view into the current batch avoids a copy for multipart framing.
    """
    for part, last in _groups(spans, ref.byte_length):
        offset = spans[part][0]
        with closing(verified_range(store, project, ref, hashes, offset, spans[last][1])) as chunks:
            for chunk in chunks:
                limit = offset + len(chunk)
                while part <= last and spans[part][0] < limit:
                    start, stop = spans[part]
                    position = max(offset, start)
                    if position == offset and stop >= limit:
                        yield part, position, chunk
                    else:
                        yield part, position, memoryview(chunk)[position - offset : stop - offset]
                    if stop > limit:
                        break
                    part += 1
                offset = limit
