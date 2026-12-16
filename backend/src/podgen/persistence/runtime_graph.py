"""Invocation-owned immutable topology, never cached permission decisions or payloads."""

from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass


@dataclass(frozen=True)
class RuntimeNode:
    project_id: object
    record_id: object
    record_kind: str
    audience: str
    references: tuple
    reference_policy: str = "legacy/1"
    execution_run_id: object | None = None
    execution_input_set_id: object | None = None

    def header(self):
        return {
            key: getattr(self, key)
            for key in (
                "project_id",
                "record_id",
                "record_kind",
                "audience",
                "execution_run_id",
                "execution_input_set_id",
                "reference_policy",
            )
        }


class RuntimeGraph:
    def __init__(self, *, max_nodes=4096, max_edges=32768):
        self.nodes = OrderedDict()
        self.owner = None
        self.max_nodes, self.max_edges, self.edge_count = max_nodes, max_edges, 0
        self._binding_frontier = None

    @contextmanager
    def bind(self, repo):
        """Enter one metadata phase. Sequential phases can use different worker threads."""
        if self.owner is not None and self.owner is not repo._runtime_graph:
            raise RuntimeError("invalid_runtime_graph_owner")
        self.owner = repo._runtime_graph
        token = repo._runtime_graph.set(self)
        try:
            yield
        finally:
            repo._runtime_graph.reset(token)

    @contextmanager
    def repeated_binding(self, repo, tx, project, reference):
        """Batch a previous traversal's revision IDs into the next live read.

        Only a single small frontier fits. Its edges and permissions may have
        changed. The caller still walks from the exact root on every read.
        """
        from .access_facts import access_facts
        from .artifact_access import FRONTIER

        facts = access_facts(repo, tx, owned_read_only=True)
        if facts is None:
            yield
            return
        key = repo.actor_id, repo.purpose, project, reference
        if self._binding_frontier is not None and self._binding_frontier[0] == key:
            facts.artifacts.load(self._binding_frontier[1])
        yield
        ids = facts.artifacts.expanded
        self._binding_frontier = (key, tuple(ids)) if 0 < len(ids) <= min(FRONTIER, self.max_nodes) else None

    def remember(self, row, references):
        node = RuntimeNode(**row, references=tuple(references))
        key = node.project_id, node.record_id
        previous = self.nodes.pop(key, None)
        if previous is not None:
            self.edge_count -= len(previous.references)
        if len(node.references) > self.max_edges:
            return  # Cache admission never truncates a record or its references.
        self.nodes[key] = node
        self.edge_count += len(node.references)
        while len(self.nodes) > self.max_nodes or self.edge_count > self.max_edges:
            _, removed = self.nodes.popitem(last=False)
            self.edge_count -= len(removed.references)

    def clear(self):
        self.nodes.clear()
        self.edge_count = 0
        self._binding_frontier = None

    def discard(self, project, identity):
        previous = self.nodes.pop((project, identity), None)
        if previous is not None:
            self.edge_count -= len(previous.references)


@contextmanager
def runtime_graph(repo):
    """Share INSERT-only headers/typed refs for this invocation, across fresh snapshots.

    No missing-node result, actor role, blob status, artifact disposition, successful
    authorization, SQL connection or semantic body enters this owner. Database
    history triggers make positive runtime nodes and their reference projection
    immutable. Every new ReadAuthorization still owns all live access decisions.
    """
    if repo._runtime_graph.get() is not None:
        yield
        return
    graph = RuntimeGraph()
    try:
        with graph.bind(repo):
            yield
    finally:
        graph.clear()
