"""A named, immutable audio binding. Every delivery rechecks its current grants."""

from collections.abc import Callable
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


def current_revision(tx, repo, project, identity, revision):
    if ProductionJournal(repo, project, identity).read_revision(tx) != revision:
        raise Conflict("episode_master_changed_reload_before_playback")
