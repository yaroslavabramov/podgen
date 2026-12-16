"""Build a verified waveform once per immutable recording without an open SQL snapshot."""

import io
import wave
from contextlib import closing, contextmanager
from threading import BoundedSemaphore

from podgen.domain.errors import ContractError
from podgen.persistence.database import json_text, one, query
from podgen.persistence.media_integrity import verified_stream
from podgen.persistence.read_authorization import object_io

# A cold derivation holds one autocommit session lock, just like the production
# journal. Bound admissions before checking out connections so waiting consumers
# cannot exhaust the pool needed to recheck permissions.
_BUILDERS = BoundedSemaphore(2)


class _Reader(io.RawIOBase):
    def __init__(self, chunks):
        self.chunks = chunks
        self.pending = memoryview(b"")

    def readable(self):
        return True

    def readinto(self, target):
        if not self.pending:
            self.pending = memoryview(next(self.chunks, b""))
        size = min(len(target), len(self.pending))
        target[:size] = self.pending[:size]
        self.pending = self.pending[size:]
        return size


@contextmanager
def _lock(repo, key):
    engine = repo.database.engine
    with _BUILDERS, engine.connect().execution_options(isolation_level="AUTOCOMMIT") as lease:
        try:
            query(lease, "SELECT pg_advisory_lock(hashtextextended(:key,0))", key=key)
            yield lease
        finally:
            try:
                query(lease, "SELECT pg_advisory_unlock(hashtextextended(:key,0))", key=key)
            except BaseException:
                lease.invalidate()
                raise


def _saved(tx, params):
    return one(
        tx,
        """SELECT payload FROM web_audio_waveforms
           WHERE project_id=:p AND audio_sha256=:sha AND algorithm=:version""",
        **params,
    )


def _derive(source, derive):
    with closing(verified_stream(source.repo, source.project, source.blob)) as chunks:
        try:
            with io.BufferedReader(_Reader(chunks)) as stream:
                result = derive(stream)
            # WAV readers stop at the data section. Consume the rest, including
            # the iterator's final length + SHA256 check, before publishing.
            for _ in chunks:
                pass
            return result
        except (EOFError, OSError, wave.Error) as error:
            raise ContractError("blob_integrity_error") from error


def load(source, algorithm, derive, *, authorize):
    repo, blob = source.repo, source.blob
    params = dict(p=source.project, sha=blob.sha256, version=algorithm)
    with repo.database.read_transaction() as tx:
        saved = _saved(tx, params)
    if saved:
        with object_io(repo):
            repo.objects.check_available(source.project, blob)
        return saved["payload"]
    with _lock(repo, f"waveform:{source.project}:{blob.sha256}:{algorithm}") as lease:
        authorize()
        saved = _saved(lease, params)
        if saved:
            return saved["payload"]
        result = _derive(source, derive)
        authorize()
        query(
            lease,
            """INSERT INTO web_audio_waveforms(project_id,audio_sha256,algorithm,payload)
               VALUES(:p,:sha,:version,CAST(:body AS jsonb)) ON CONFLICT DO NOTHING""",
            **params,
            body=json_text(result),
        )
        return result
