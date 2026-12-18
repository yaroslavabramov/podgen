"""Frontier reads of typed runtime references, without retaining semantic payloads."""

from itertools import batched

from podgen.domain.contracts.common import ArtifactRef, BlobRef, RuntimeRef

from .blob_access import BLOB_FACTS
from .runtime_frontier import sources, visible_rows

_SOURCES = sources("l.runtime_record_id=ANY(CAST(:records AS uuid[]))")

# Runtime roots often introduce both blob and semantic references. Read those
# independent frontiers together without multiplying their cardinalities.
_SOURCES_WITH_BLOBS = f"""
SELECT s.*,NULL::uuid AS project_id,NULL::text AS storage_key,NULL::text AS sha256,
       NULL::bigint AS byte_length,NULL::text AS media_type
FROM ({_SOURCES}) s
UNION ALL SELECT NULL,NULL,b.* FROM ({BLOB_FACTS}) b
"""


class RuntimeFacts:
    def __init__(self, tx, blobs, artifacts, *, publication=None):
        self.tx, self.blobs, self.artifacts = tx, blobs, artifacts
        self.reset()
        self.publication = publication

    def reset(self):
        self.rows, self.references, self.missing = {}, {}, set()
        self.semantic_sources = {}

    def prefetch(self, project, references, *, blob_keys=()):
        self._closure(project, [reference.record_id for reference in references], blob_keys=blob_keys)

    def require(self, repo, project, references, *, blob_keys=(), reader=None):
        self._closure(
            project, [reference.record_id for reference in references], blob_keys=blob_keys, reader=reader
        )

    def row(self, project, reference):
        self._closure(project, [reference.record_id])
        row = self.rows.get((project, reference.record_id))
        return row if row is not None and row["record_kind"] == reference.record_kind else None

    def _closure(self, project, identities, *, blob_keys=(), reader=None):
        from .runtime_frontier import load

        if self.publication is not None:
            self.publication.sync()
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
        known = {identity for owner, identity in self.rows if owner == project}
        found = set()
        for row in load(self.tx, project, pending, known, reader=reader):
            self._accept(row)
            found.add(row["record_id"])
        loaded = found
        self.missing.update((project, identity) for identity in pending - found)
        # Live blob/role/privacy facts are loaded into this snapshot only, even
        # when every immutable runtime edge came from the invocation owner.
        blob_keys = set(blob_keys)
        for identity in loaded:
            references = self.references[project, identity]
            blob_keys.update(ref.storage_key for ref in references if isinstance(ref, BlobRef))
        self._live_facts(project, blob_keys, reader)
        if reader is not None:
            reader.repo.authorize_project(self.tx, project)

    def _accept(self, row):
        key = row["project_id"], row["record_id"]
        self.rows[key] = {
            field: row[field]
            for field in (
                "project_id",
                "record_id",
                "record_kind",
                "audience",
                "reference_policy",
            )
        }
        refs = [ArtifactRef.model_validate(value) for value in row["artifact_references"]]
        refs.extend(RuntimeRef.model_validate(value) for value in row["runtime_references"])
        for item in row["blob_references"]:
            ref = BlobRef.model_validate(item["reference"])
            refs.append(ref)
            if binding := item["binding"]:
                self.blobs.rows[key[0], ref.storage_key] = dict(binding, project_id=key[0])
        self.semantic_sources[key] = row["semantic_sources"]
        self.references[key] = refs

    def _live_facts(self, project, blob_keys, reader):
        keys = self.blobs.pending(project, blob_keys)
        for blobs in batched(keys, 64):
            if reader is None:
                self.blobs.load(project, blobs)
                continue
            for row in visible_rows(
                self.tx,
                project,
                reader,
                _SOURCES_WITH_BLOBS,
                records=[],
                keys=list(blobs),
            ):
                if row["runtime_record_id"] is not None:
                    self.semantic_sources[project, row["runtime_record_id"]].append(
                        {field: row[field] for field in ("runtime_record_id", "last_input_id")}
                    )
                else:
                    self.blobs.rows[project, row["storage_key"]] = row
