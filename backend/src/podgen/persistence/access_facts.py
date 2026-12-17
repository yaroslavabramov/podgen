"""One owner for reachable authorization facts in a bounded snapshot."""

from .artifact_access import ArtifactFacts
from .blob_access import BlobFacts
from .database import query
from .read_authorization import authorization_state, checked_node
from .runtime_access import RuntimeFacts


def access_facts(repo, tx, *, same_inputs_as=None, owned_read_only=False):
    state = authorization_state(repo, tx)
    if (
        state is None
        or state.transaction is not tx
        or state.actor != repo.actor_id
        or state.purpose != repo.purpose
        or (owned_read_only and state.owner is None)
    ):
        return None
    return checked_node(repo, tx, ("access_facts",), lambda: AccessFacts(repo, tx, same_inputs_as))


class AccessFacts:
    def __init__(self, repo, tx, same_inputs_as=None):
        from .publication_scope import owner_for

        self.publication = owner_for(tx)
        self.repo, self.tx = repo, tx
        state = authorization_state(repo, tx)
        if self.publication is not None:
            self.roles = self.publication.roles_for(repo.actor_id)
        elif (
            state is not None
            and state.transaction is tx
            and state.owner is not None
            and state.owner.lock is None
        ):
            # Membership alone is independent of purpose in one read-only snapshot.
            self.roles = state.owner.roles.setdefault(repo.actor_id, {})
        else:
            self.roles = {}
        self.blobs = BlobFacts(repo, tx, self.role, publication=self.publication)
        # Only the paired audience checks of identical input refs opt in. An
        # independent reader may compile a different set of required inputs.
        if same_inputs_as is not None and same_inputs_as._can_share(repo, tx):
            self.roles.update(same_inputs_as.roles)
            self.blobs.rows = same_inputs_as.blobs.rows
            self.artifacts = same_inputs_as.artifacts
            self.runtimes = same_inputs_as.runtimes.for_reader(self.blobs)
            return
        self.artifacts = ArtifactFacts(tx, self.blobs.rows, publication=self.publication)
        self.runtimes = RuntimeFacts(
            tx,
            self.blobs,
            self.artifacts,
            graph=repo._runtime_graph.get(),
            cache_writes=state is not None and state.transaction is tx and state.owner is not None,
            publication=self.publication,
        )

    def _can_share(self, repo, tx):
        state = authorization_state(self.repo, tx)
        return (
            self.tx is tx
            and state is not None
            and state.transaction is tx
            and state.actor == repo.actor_id
            and state.purpose != repo.purpose
            and state.completed.get(("access_facts",)) is self
            and (self.publication is not None or state.owner is not None)
        )

    def reset(self, *, preserve_roles=False):
        if not preserve_roles:
            self.roles.clear()
        self.blobs.rows.clear()
        self.artifacts.reset()
        self.runtimes.reset()

    def prefetch_runtime_links(self):
        """Load artifact→runtime frontiers as a union, before scalar authorization.

        This fetches metadata only. Every owner, kind, audience, grant, withdrawal
        and active-path check still runs at the existing authorization boundary.
        New runtime frontiers can discover more artifacts; each artifact's links
        enter the queue once in this snapshot.
        """
        from collections import defaultdict

        from podgen.domain.contracts.common import RuntimeRef

        while self.artifacts.runtime_frontiers:
            groups = defaultdict(set)
            while self.artifacts.runtime_frontiers:
                owner, links = self.artifacts.runtime_frontiers.popleft()
                groups[owner].update(RuntimeRef(**link) for link in links)
            for owner, references in groups.items():
                self.runtimes.prefetch(owner, references)

    def role(self, project):
        if self.repo.in_workspace(project):
            return dict(role="evaluator")
        if self.publication is not None:
            self.publication.sync()
        if project not in self.roles:
            rows = list(
                query(
                    self.tx,
                    "SELECT role FROM project_members WHERE project_id=:p AND actor_id=:a",
                    p=project,
                    a=self.repo.actor_id,
                ).mappings()
            )
            self.roles[project] = dict(rows[0]) if rows else None
        return self.roles[project]
