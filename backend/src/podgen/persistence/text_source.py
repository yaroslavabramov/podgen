"""Authorized, checksum-verified Unicode ranges without retaining a corpus in RAM."""

import codecs
from contextlib import contextmanager

from podgen.domain.contracts.common import ArtifactRef
from podgen.domain.errors import AccessDenied, ContractError

from .read_authorization import checked_node, object_io, read_connection, read_operation
from .text_projections import ProjectionFiles, active_files
from .text_projections import text_projections as text_projections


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
        self.sha256 = blob.sha256
        self._local = None
        self._length = None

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

    def _write_projection(self, owner, output):
        decoder = codecs.getincrementaldecoder("utf-8")()
        remaining = self.blob.byte_length
        with object_io(self.repo):
            for chunk in self.repo.objects.iter_read(owner, self.blob):
                remaining -= len(chunk)
                if remaining < 0:
                    raise ContractError("blob_integrity_error")
                output.write(decoder.decode(chunk).encode("utf-32-le"))
        if remaining:
            raise ContractError("blob_integrity_error")
        output.write(decoder.decode(b"", final=True).encode("utf-32-le"))

    @contextmanager
    def _ensure(self):
        files = active_files()
        if files is None:
            # Standalone users retain a single projection for this value only.
            if self._local is None:
                self._local = ProjectionFiles(max_files=1)
            files = self._local
        # A concurrent builder can be waiting on a remote object. Wait for
        # the projection before opening this reader's authorization snapshot.
        with (
            files.access() as get,
            authorized_blob(self.repo, self.project, self.reference, self.blob, self.prepared) as owner,
        ):
            key = self.sha256, self.blob.byte_length
            stream, size = get(key, lambda output: self._write_projection(owner, output))
            yield stream, size // 4
        self._length = size // 4

    def verify(self):
        with self._ensure():
            pass

    def authorize(self):
        """Check this exact binding for metadata use, without opening its content."""
        _authorize_binding(self.repo, self.project, self.reference, self.blob, self.prepared)

    def __len__(self):
        if self._length is None:
            self.verify()
        return self._length

    def __getitem__(self, key):
        with self._ensure() as (stream, length):
            if isinstance(key, slice):
                start, stop, step = key.indices(length)
                if step != 1:
                    stream.seek(0)
                    return stream.read().decode("utf-32-le")[key]
            else:
                start = key + length if key < 0 else key
                if not 0 <= start < length:
                    raise IndexError(key)
                stop = start + 1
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
