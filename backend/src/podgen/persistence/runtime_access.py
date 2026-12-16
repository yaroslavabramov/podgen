"""Frontier reads of typed runtime references, without retaining semantic payloads."""

from itertools import batched, zip_longest

from podgen.domain.contracts.common import ArtifactRef, BlobRef, RuntimeRef

from .blob_access import BLOB_FACTS
from .runtime_frontier import sources, visible_rows

_SOURCES = sources("l.runtime_record_id=ANY(CAST(:records AS uuid[]))")

# Runtime roots often introduce both blob and semantic references. Read those
# independent frontiers together without multiplying their cardinalities.
_SOURCES_WITH_BLOBS = f"""
SELECT s.*,NULL::uuid AS project_id,NULL::text AS storage_key,NULL::text AS sha256,
       NULL::bigint AS byte_length,NULL::text AS media_type,
       NULL::boolean AS access_revoked,NULL::boolean AS evaluator_only
FROM ({_SOURCES}) s
UNION ALL SELECT NULL,NULL,NULL,b.* FROM ({BLOB_FACTS}) b
"""


class RuntimeFacts:
    def __init__(self, tx, blobs, artifacts, *, graph=None, cache_writes=False, publication=None):
        self.tx, self.blobs, self.artifacts, self.graph = tx, blobs, artifacts, graph
        self.reset()
        # Only the owned READ ONLY transaction can publish positive metadata.
        # A writable archive transaction may reuse committed metadata, but its
        # inserts must never escape a rollback through this invocation owner.
        self.cache_writes = cache_writes
        self.publication = publication

    def for_reader(self, blobs):
        """Share raw metadata, keeping the new reader's provenance checks independent."""
        view = RuntimeFacts(self.tx, blobs, self.artifacts, publication=self.publication)
        view.rows, view.references, view.missing = self.rows, self.references, self.missing
        view.semantic_sources = self.semantic_sources
        return view

    def reset(self):
        self.rows, self.references, self.missing = {}, {}, set()
        self.semantic_sources = {}
        self.checked_provenance = set()
        self.bound_artifacts = set()

    def prefetch(self, project, references, *, blob_keys=()):
        self._closure(project, [reference.record_id for reference in references], blob_keys=blob_keys)

    def require(self, repo, project, references, *, blob_keys=(), use_bindings=False, reader=None):
        from .private_journal.semantic_access import authorize_closure

        # Compilation must walk every edge so it can emit complete resources.
        # A normal evaluation read can discharge matching edges from a live set.
        deferred = self._closure(
            project,
            [reference.record_id for reference in references],
            blob_keys=blob_keys,
            reader=reader,
            defer_artifacts=use_bindings and repo.purpose == "evaluation",
        )
        authorize_closure(repo, self, project, references, artifacts=deferred)
        if deferred:
            self.artifacts.expand(
                ref.revision_id for ref in deferred if (project, ref) not in self.bound_artifacts
            )

    def row(self, project, reference):
        self._closure(project, [reference.record_id])
        row = self.rows.get((project, reference.record_id))
        return row if row is not None and row["record_kind"] == reference.record_kind else None

    def _closure(self, project, identities, *, blob_keys=(), defer_artifacts=False, reader=None):
        from .runtime_frontier import load

        if self.publication is not None:
            self.publication.sync()
        graph = self.graph
        pending = {
            identity
            for identity in identities
            if (project, identity) not in self.rows and (project, identity) not in self.missing
        }
        if not pending:
            if reader is not None:
                reader.repo.authorize_project(self.tx, project)
            if blob_keys:
                self.blobs.load(project, blob_keys)
            return
        loaded, cached = set(), set()
        while pending:
            requested = pending
            pending = set()
            unknown = set()
            for identity in requested:
                key = project, identity
                if key in self.rows or key in self.missing:
                    continue
                node = graph.nodes.get(key) if graph is not None else None
                if node is None:
                    unknown.add(identity)
                else:
                    self.rows[key] = node.header()
                    self.references[key] = node.references
                    loaded.add(identity)
                    cached.add(identity)
                    if node.execution_input_set_id is None:
                        pending.update(
                            ref.record_id for ref in node.references if isinstance(ref, RuntimeRef)
                        )
            if not unknown:
                continue
            known = {identity for owner, identity in self.rows if owner == project}
            if graph is not None:
                known.update(identity for owner, identity in graph.nodes if owner == project)
            found = set()
            for row in load(self.tx, project, unknown, known, reader=reader):
                key = project, row["record_id"]
                self._accept(row)
                header, references = self.rows[key], self.references[key]
                found.add(row["record_id"])
                if header["execution_input_set_id"] is None:
                    pending.update(ref.record_id for ref in references if isinstance(ref, RuntimeRef))
                if graph is not None and self.cache_writes:
                    graph.remember(header, references)
            loaded.update(found)
            self.missing.update((project, identity) for identity in unknown - found)
        # Live blob/role/privacy facts are loaded into this snapshot only, even
        # when every immutable runtime edge came from the invocation owner.
        artifacts, blob_keys = set(), set(blob_keys)
        for identity in loaded:
            references = self.references[project, identity]
            artifacts.update(ref for ref in references if isinstance(ref, ArtifactRef))
            blob_keys.update(ref.storage_key for ref in references if isinstance(ref, BlobRef))
        self._live_facts(project, cached, blob_keys, reader)
        if reader is not None:
            # A cached acquisition checkpoint can have no mutable runtime
            # edges. Establish membership before reading even its artifacts.
            reader.repo.authorize_project(self.tx, project)
        if not defer_artifacts:
            self.artifacts.expand(ref.revision_id for ref in artifacts)
        return artifacts if defer_artifacts else None

    def _accept(self, row):
        key = row["project_id"], row["record_id"]
        self.rows[key] = {
            field: row[field]
            for field in (
                "project_id",
                "record_id",
                "record_kind",
                "audience",
                "execution_run_id",
                "execution_input_set_id",
                "reference_policy",
            )
        }
        refs = [ArtifactRef.model_validate(value) for value in row["artifact_references"]]
        if row["execution_input_set_id"] is None:
            refs.extend(RuntimeRef.model_validate(value) for value in row["runtime_references"])
        # Only immutable references enter RuntimeGraph. Actual registrations
        # and semantic denials belong to this transaction alone.
        for item in row["blob_references"]:
            ref = BlobRef.model_validate(item["reference"])
            refs.append(ref)
            if binding := item["binding"]:
                self.blobs.rows[key[0], ref.storage_key] = dict(binding, project_id=key[0])
        self.semantic_sources[key] = row["semantic_sources"]
        self.references[key] = refs

    def _live_facts(self, project, loaded, blob_keys, reader):
        sources = []
        for identity in loaded:
            key = project, identity
            self.semantic_sources[key] = []
            if self.rows[key].get("reference_policy") != "acquisition-journal/2":
                sources.append(identity)
        keys = self.blobs.pending(project, blob_keys)
        for records, blobs in zip_longest(batched(sources, 64), batched(keys, 64)):
            if not records and reader is None:
                self.blobs.load(project, blobs)
                continue
            for row in visible_rows(
                self.tx,
                project,
                reader,
                _SOURCES_WITH_BLOBS if blobs else _SOURCES,
                records=list(records or ()),
                keys=list(blobs or ()),
            ):
                if row["runtime_record_id"] is not None:
                    self.semantic_sources[project, row["runtime_record_id"]].append(
                        {field: row[field] for field in ("runtime_record_id", "input_set_id", "denied")}
                    )
                else:
                    self.blobs.rows[project, row["storage_key"]] = row
