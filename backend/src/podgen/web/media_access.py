"""A named, immutable audio binding. Every delivery rechecks its current grants."""

from collections.abc import Callable
from dataclasses import dataclass, field
from uuid import UUID

from podgen.domain.contracts.common import BlobRef, RuntimeRef
from podgen.domain.errors import AccessDenied, Conflict
from podgen.persistence.database import one
from podgen.persistence.execution.reads import current_inputs
from podgen.persistence.read_authorization import read_connection, read_operation
from podgen.persistence.repository import Repository
from podgen.persistence.runtime_graph import RuntimeGraph
from podgen.persistence.text_source import authorized_blob


@current_inputs
def _authorize(repo, source):
    with source.graph.bind(repo), read_operation(repo):
        with read_connection(repo) as tx:
            source.check_scope(tx)
        # Validate the complete runtime closure and this exact linked blob.
        with authorized_blob(repo, source.project, source.reference, source.blob):
            pass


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
    row = one(
        tx,
        """SELECT revision FROM episode_production_runs
        WHERE project_id=:p AND actor_id=:actor AND run_id=:r""",
        p=project,
        actor=repo.actor_id,
        r=identity,
    )
    if row is None:
        raise AccessDenied()
    if row["revision"] != revision:
        raise Conflict("episode_master_changed_reload_before_playback")
