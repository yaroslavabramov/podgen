"""One bounded set of disposable UTF-32 files per operation. No authorization lives here."""

import tempfile
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock
from weakref import finalize

from podgen.domain.errors import ContractError

MAX_BYTES = 256 * 1024 * 1024
MAX_FILES = 128
_ACTIVE = ContextVar("podgen_text_projections", default=None)


def _release(files):
    while files:
        stream, _ = files.popitem()[1]
        stream.close()


class ProjectionFiles:
    def __init__(self, max_bytes=MAX_BYTES, max_files=MAX_FILES):
        if max_bytes < 1 or max_files < 1:
            raise ValueError("invalid_text_projection_limits")
        self.max_bytes, self.max_files = max_bytes, max_files
        self.files = OrderedDict()
        self.retained = 0
        self.lock = Lock()
        self.cleanup = finalize(self, _release, self.files)

    @contextmanager
    def access(self):
        # This is local to one task. A caller in a child thread cannot race
        # another seek, eviction or scope exit, or publish after close().
        with self.lock:
            if not self.cleanup.alive:
                raise ContractError("text_projection_scope_closed")
            yield self._get

    def _get(self, key, build):
        if key not in self.files:
            # Reserve worst-case space before reading. A single oversize
            # source may displace the cache, never truncate its contents.
            bound = 4 * key[1]
            while self.files and (
                len(self.files) >= self.max_files or self.retained + bound > self.max_bytes
            ):
                stream, size = self.files.popitem(last=False)[1]
                stream.close()
                self.retained -= size
            stream = tempfile.TemporaryFile()
            try:
                build(stream)
                stream.flush()
                size = stream.tell()
                if size > bound:
                    raise ContractError("blob_integrity_error")
                self.files[key] = stream, size
                self.retained += size
            except BaseException:
                stream.close()
                raise
        self.files.move_to_end(key)
        return self.files[key]

    def close(self):
        with self.lock:
            self.cleanup()
            self.retained = 0


def active_files():
    return _ACTIVE.get()


@contextmanager
def text_projections(*, max_bytes=MAX_BYTES, max_files=MAX_FILES):
    """Nested journal operations reuse the job owner, including across SQL snapshots."""
    existing = active_files()
    if existing is not None:
        yield existing
        return
    files = ProjectionFiles(max_bytes, max_files)
    token = _ACTIVE.set(files)
    try:
        yield files
    finally:
        _ACTIVE.reset(token)
        files.close()
