"""Build a verified waveform once per immutable recording without an open SQL snapshot."""

import io
import wave
from contextlib import closing

from podgen.domain.errors import ContractError
from podgen.persistence.database import json_text, one, query
from podgen.persistence.media_integrity import media_derivation, verified_stream
from podgen.persistence.read_authorization import object_io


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


def load(source, algorithm, derive):
    repo, blob = source.repo, source.blob
    params = dict(p=source.project, sha=blob.sha256, version=algorithm)
    with repo.database.read_transaction() as tx:
        saved = _saved(tx, params)
    if not saved:
        key = f"waveform:{source.project}:{blob.sha256}:{algorithm}"
        with media_derivation(repo, key) as lease:
            source.authorize()
            saved = _saved(lease, params)
            if not saved:
                result = _derive(source, derive)
                source.authorize()
                query(
                    lease,
                    """INSERT INTO web_audio_waveforms(project_id,audio_sha256,algorithm,payload)
                       VALUES(:p,:sha,:version,CAST(:body AS jsonb)) ON CONFLICT DO NOTHING""",
                    **params,
                    body=json_text(result),
                )
                return result
    check_available(source)
    return saved["payload"]


def check_available(source):
    with object_io(source.repo):
        source.repo.objects.check_available(source.project, source.blob)
