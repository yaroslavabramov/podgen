"""Bounded immutable data for one invocation. Live access belongs to each transaction."""

import json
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
    def __init__(self, *, max_nodes=4096, max_edges=32768, max_bytes=2 * 1024 * 1024):
        self.nodes = OrderedDict()
        self.written = OrderedDict()
        self.max_bytes, self.byte_count = max_bytes, 0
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
        self._add(RuntimeNode(**row, references=tuple(references)))

    def pending(self):
        return RuntimeGraph(max_nodes=self.max_nodes, max_edges=self.max_edges, max_bytes=self.max_bytes)

    def inserted(self, project, ref, audience, links, body):
        # Only ordinary runtime inserts use this exact typed projection.
        # Policy-specific journals load their projections from PostgreSQL.
        node = RuntimeNode(project, ref.record_id, ref.record_kind, audience, tuple(dict.fromkeys(links)))
        self._add(node, body.encode() if len(body) <= self.max_bytes else None)

    def publish_to(self, owner):
        for key, node in self.nodes.items():
            owner._add(node, self.written.get(key))

    def payload(self, project, ref):
        key = project, ref.record_id
        body = self.written.get(key)
        if body is not None and self.nodes[key].record_kind == ref.record_kind:
            return json.loads(body)

    def _add(self, node, body=None):
        key = node.project_id, node.record_id
        self.discard(*key)
        if len(node.references) > self.max_edges:
            return  # Cache admission never truncates a record or its references.
        self.nodes[key] = node
        self.edge_count += len(node.references)
        while len(self.nodes) > self.max_nodes or self.edge_count > self.max_edges:
            self.discard(*next(iter(self.nodes)))
        if body is not None and len(body) <= self.max_bytes and key in self.nodes:
            self.written[key] = body
            self.byte_count += len(body)
            while self.byte_count > self.max_bytes:
                self.byte_count -= len(self.written.popitem(last=False)[1])

    def clear(self):
        self.nodes.clear()
        self.written.clear()
        self.byte_count = 0
        self.edge_count = 0
        self._binding_frontier = None

    def discard(self, project, identity):
        self.byte_count -= len(self.written.pop((project, identity), b""))
        previous = self.nodes.pop((project, identity), None)
        if previous is not None:
            self.edge_count -= len(previous.references)


@contextmanager
def runtime_graph(repo):
    """Share INSERT-only headers/typed refs for this invocation, across fresh snapshots.

    Only bodies inserted and committed by this invocation can be reused, after
    full authorization. No grants, mutable facts or misses enter this owner. Database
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
