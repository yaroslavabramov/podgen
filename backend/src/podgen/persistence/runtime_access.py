"""Frontier reads of typed runtime references, without retaining semantic payloads."""

from podgen.domain.contracts.common import ArtifactRef, BlobRef, RuntimeRef

from .database import query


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

    def prefetch(self, project, references, *, blob_keys=()):
        self._closure(project, [reference.record_id for reference in references], blob_keys=blob_keys)

    def require(self, repo, project, references, *, blob_keys=()):
        from .private_journal.semantic_access import authorize_closure

        self.prefetch(project, references, blob_keys=blob_keys)
        authorize_closure(repo, self, project, references)

    def row(self, project, reference):
        self._closure(project, [reference.record_id])
        row = self.rows.get((project, reference.record_id))
        return row if row is not None and row["record_kind"] == reference.record_kind else None

    def _closure(self, project, identities, *, blob_keys=()):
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
            if blob_keys:
                self.blobs.load(project, blob_keys)
            return
        loaded = set()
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
            for row in load(self.tx, project, unknown, known):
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
        artifact_ids, blob_keys = set(), set(blob_keys)
        for identity in loaded:
            references = self.references[project, identity]
            artifact_ids.update(ref.revision_id for ref in references if isinstance(ref, ArtifactRef))
            blob_keys.update(ref.storage_key for ref in references if isinstance(ref, BlobRef))
        self.artifacts.expand(artifact_ids)
        self.blobs.load(project, blob_keys)
        self._semantic_sources(project, loaded)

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
        refs.extend(BlobRef.model_validate(value) for value in row["blob_references"])
        self.references[key] = refs

    def _semantic_sources(self, project, loaded):
        pending = []
        for identity in loaded:
            key = project, identity
            if self.rows[key].get("reference_policy") == "acquisition-journal/2":
                self.semantic_sources[key] = []
            else:
                pending.append(identity)
        for offset in range(0, len(pending), 64):
            batch = pending[offset : offset + 64]
            for identity in batch:
                self.semantic_sources[project, identity] = []
            for row in query(
                self.tx,
                """SELECT l.runtime_record_id,e.entry_id,e.input_set_id,
                EXISTS(SELECT 1 FROM execution_entry_denials d
                    WHERE d.project_id=e.project_id AND d.entry_id=e.entry_id)
                OR EXISTS(SELECT 1 FROM blob_access_revocations v
                    WHERE v.project_id=e.project_id AND e.owned_hashes @> ARRAY[v.sha256]) AS denied
                FROM semantic_execution_links l JOIN execution_entries e USING(project_id,entry_id)
                WHERE l.project_id=:p AND l.runtime_record_id=ANY(CAST(:ids AS uuid[]))""",
                p=project,
                ids=batch,
            ).mappings():
                self.semantic_sources[project, row["runtime_record_id"]].append(dict(row))

    def payload(self, project, reference):
        # Caller authorizes the node first. A full body is fetched only for an
        # explicit public read and is never retained in authorization facts.
        return query(
            self.tx,
            "SELECT payload FROM runtime_records WHERE project_id=:p AND record_id=:r AND record_kind=:k",
            p=project,
            r=reference.record_id,
            k=reference.record_kind,
        ).scalar_one()
