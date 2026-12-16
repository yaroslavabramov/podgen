"""A named, immutable audio binding. Every delivery rechecks its current grants."""

from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field
from uuid import UUID

from podgen.domain.contracts.common import BlobRef, RuntimeRef
from podgen.domain.errors import Conflict
from podgen.episodes.production.journal import ProductionJournal
from podgen.persistence.blob_binding import authorize_binding
from podgen.persistence.execution.reads import current_inputs
from podgen.persistence.read_authorization import read_connection, read_operation
from podgen.persistence.repository import Repository
from podgen.persistence.runtime_graph import RuntimeGraph
from podgen.runtime.evaluation.audio.journal import AudioJournal

from . import content


@current_inputs
def _authorize(repo, source):
    with source.graph.bind(repo), read_operation(repo):
        with read_connection(repo) as tx:
            source.check_scope(tx)
            with source.graph.repeated_binding(repo, tx, source.project, source.reference):
                authorize_binding(repo, source.project, source.reference, source.blob)


@dataclass(frozen=True)
class AudioSource:
    repo: Repository
    project: UUID
    reference: RuntimeRef
    blob: BlobRef
    check_scope: Callable
    # A response can switch worker threads between two reads. Bind only inside
    # each metadata phase. Never retain a read snapshot across storage or sends.
    graph: RuntimeGraph = field(default_factory=RuntimeGraph, compare=False, repr=False)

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

    graph = RuntimeGraph()
    with graph.bind(repo), read_operation(repo):
        with read_connection(repo) as tx:
            store.authorize(tx)
            row = ProductionJournal(repo, project, identity).read(tx=tx)
        if row["revision"] != revision:
            raise Conflict("episode_master_changed_reload_before_playback")
        audio, binding, subject = content.master(repo, project, row)
        blob = BlobRef.model_validate(subject["audio_blob"])
        source = AudioSource(repo, project, binding.ref, blob, check, graph)
        yield Recording(source, audio, subject, row["configuration"])
