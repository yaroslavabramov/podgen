"""Authorized, checksum-verified Unicode ranges without retaining a corpus in RAM."""

import codecs
import tempfile
from contextlib import contextmanager
from pathlib import Path
from threading import Lock

from podgen.domain.contracts.common import ArtifactRef
from podgen.domain.errors import AccessDenied

from .read_authorization import checked_node, object_io, read_connection, read_operation

_CACHE = tempfile.TemporaryDirectory(prefix="podgen-unicode-")
_LOCK = Lock()


def _authorize_binding(repo, project, reference, blob, prepared=None):
    if prepared is not None:
        from .execution.text import authorize_text

        return authorize_text(repo, *prepared, project, reference, blob)
    with read_connection(repo) as tx:

        def check():
            from .access_facts import access_facts

            facts = access_facts(repo, tx)
            if isinstance(reference, ArtifactRef):
                row = repo._authorize_artifact(tx, project, reference)
                if (
                    row["project_id"] != project
                    or blob not in facts.artifacts.bindings[reference.revision_id]
                ):
                    raise AccessDenied()
            else:
                repo._runtime(tx, project, reference)
                if blob not in facts.runtimes.references[project, reference.record_id]:
                    raise AccessDenied()
            repo._check_blob(tx, project, blob)
            return True

        checked_node(repo, tx, ("text_binding", project, reference, blob), check)
        return project


@contextmanager
def authorized_blob(repo, project, reference, blob, prepared=None):
    # SQL phase ends before yielding to the object reader. Remote object_io then
    # releases its snapshot; returning bytes always rechecks fresh authorization.
    with read_operation(repo):
        owner = _authorize_binding(repo, project, reference, blob, prepared)
        yield owner
        _authorize_binding(repo, project, reference, blob, prepared)


class VerifiedText:
    def __init__(self, repo, project, reference, blob):
        self.repo, self.project, self.reference, self.blob = repo, project, reference, blob
        self.prepared = None
        self.blob_project = project
        self.sha256 = blob.sha256
        self.path = Path(_CACHE.name) / blob.sha256

    def bind_execution(self, store, run_id):
        self.repo = store.repo
        self.prepared = (store, run_id)

    def __eq__(self, other):
        if not isinstance(other, VerifiedText):
            return NotImplemented
        return (self.project, self.reference, self.blob, self.repo.actor_id) == (
            other.project,
            other.reference,
            other.blob,
            other.repo.actor_id,
        )

    def _ensure(self):
        if self.path.exists():
            return
        with _LOCK:
            if self.path.exists():
                return
            decoder = codecs.getincrementaldecoder("utf-8")()
            # Publish only after the complete raw stream passed checksum/length
            # verification and strict UTF-8 decoding. The cache is a projection.
            with tempfile.NamedTemporaryFile(dir=_CACHE.name, delete=False) as output:
                temporary = Path(output.name)
                try:
                    with object_io(self.repo):
                        for chunk in self.repo.objects.iter_read(self.blob_project, self.blob):
                            output.write(decoder.decode(chunk).encode("utf-32-le"))
                    output.write(decoder.decode(b"", final=True).encode("utf-32-le"))
                    output.flush()
                    temporary.replace(self.path)
                finally:
                    temporary.unlink(missing_ok=True)

    def verify(self):
        with authorized_blob(self.repo, self.project, self.reference, self.blob, self.prepared) as owner:
            self.blob_project = owner
            self._ensure()

    def authorize(self):
        """Check this exact binding for metadata use, without opening its content."""
        _authorize_binding(self.repo, self.project, self.reference, self.blob, self.prepared)

    def __len__(self):
        if not self.path.exists():
            self.verify()
        return self.path.stat().st_size // 4

    def __getitem__(self, key):
        with authorized_blob(self.repo, self.project, self.reference, self.blob, self.prepared) as owner:
            self.blob_project = owner
            self._ensure()
            length = self.path.stat().st_size // 4
            if isinstance(key, slice):
                start, stop, step = key.indices(length)
                if step != 1:
                    return str(self)[key]
            else:
                start = key + length if key < 0 else key
                if not 0 <= start < length:
                    raise IndexError(key)
                stop = start + 1
            with self.path.open("rb") as stream:
                stream.seek(start * 4)
                return stream.read(max(0, stop - start) * 4).decode("utf-32-le")

    def __str__(self):
        return self[:]

    def encode(self, encoding="utf-8"):
        return str(self).encode(encoding)

    def find(self, text, start=0):
        if not text:
            return min(max(0, start), len(self))
        cursor = max(0, start)
        while cursor < len(self):
            value = self[cursor : cursor + 16384 + len(text)]
            found = value.find(text)
            if found >= 0:
                return cursor + found
            cursor += 16384
        return -1


def verified_text(repo, project, reference, blob):
    return VerifiedText(repo, project, reference, blob)
