"""A named, immutable audio binding. Every delivery rechecks its current grants."""

from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from uuid import UUID

from podgen.domain.contracts.common import BlobRef, RuntimeRef
from podgen.domain.errors import Conflict
from podgen.episodes.production.journal import ProductionJournal
from podgen.persistence.blob_binding import authorize_binding
from podgen.persistence.read_authorization import read_connection, read_operation
from podgen.persistence.repository import Repository
from podgen.runtime.recording.journal import AudioJournal

from . import content


def _authorize(repo, source):
    with read_operation(repo):
        with read_connection(repo) as tx:
            source.check_scope(tx)
            authorize_binding(repo, source.project, source.reference, source.blob)


@dataclass(frozen=True)
class AudioSource:
    repo: Repository
    project: UUID
    reference: RuntimeRef
    blob: BlobRef
    check_scope: Callable

    def authorize(self):
        _authorize(self.repo, self)


@dataclass(frozen=True)
class Recording:
    source: AudioSource
    journal: AudioJournal
    subject: dict
    configuration: dict


@contextmanager
def episode_recording(store, identity, revision):
    """Resolve the master once for playback, download or waveform metadata."""
    repo, project = store.repo, store.project

    def check(tx):
        store.authorize_episode(tx, identity, revision)

    with read_operation(repo):
        with read_connection(repo) as tx:
            store.authorize(tx)
            row = ProductionJournal(repo, project, identity).read(tx=tx)
        if row["revision"] != revision:
            raise Conflict("episode_master_changed_reload_before_playback")
        audio, binding, subject = content.master(repo, project, row)
        blob = BlobRef.model_validate(subject["audio_blob"])
        source = AudioSource(repo, project, binding.ref, blob, check)
        yield Recording(source, audio, subject, row["configuration"])
