"""Batch read typed artifact inputs within one snapshot."""

from uuid import UUID

from podgen.domain.contracts.common import ArtifactRef, BlobRef, RuntimeRef

FRONTIER = 64


class ArtifactFacts:
    def __init__(self, tx, blob_rows, *, publication=None):
        self.tx, self.blob_rows = tx, blob_rows
        self.publication = publication
        self.reset()

    def reset(self):
        self.rows, self.bindings = {}, {}
        self.integrity_blobs = {}
        self.missing = set()

    def row(self, reference):
        self.load([reference.revision_id])
        row = self.rows.get(reference.revision_id)
        if row is None or row["artifact_id"] != reference.artifact_id or row["kind"] != reference.kind:
            return None
        return row

    def load(self, identities):
        if self.publication is not None:
            self.publication.sync()
        identities = tuple(identities)
        pending = [
            identity
            for identity in set(identities)
            if identity not in self.rows and identity not in self.missing
        ]
        for offset in range(0, len(pending), FRONTIER):
            self._load_frontier(pending[offset : offset + FRONTIER])

    def _load_frontier(self, identities):
        from .artifact_frontier import load

        loaded = list(load(self.tx, identities))
        self.accept_frontier(loaded, identities)

    def accept_frontier(self, loaded, identities=()):
        """Consume metadata read on this snapshot, including prefetched policy rows."""
        missing = set(identities) - {row["revision_id"] for row in loaded}
        self.missing.update(missing)
        for value in loaded:
            row = dict(value)
            graph = row.pop("access_graph")
            identity = row["revision_id"]
            if identity in self.rows:
                continue
            self.rows[identity] = row
            self.bindings[identity], self.integrity_blobs[identity] = [], []
            row["input_refs"] = tuple(ArtifactRef.model_validate(value) for value in row["input_refs"])
            for blob in graph["blobs"]:
                blob["project_id"] = UUID(blob["project_id"])
                self.blob_rows[blob["project_id"], blob["storage_key"]] = blob
                self.integrity_blobs[identity].append(
                    dict(purpose=blob["binding_purpose"], hash=blob["sha256"])
                )
                self.bindings[identity].append(
                    BlobRef(
                        **{key: blob[key] for key in ("storage_key", "sha256", "byte_length", "media_type")}
                    )
                )
            row["runtimes"] = tuple(RuntimeRef.model_validate(link) for link in graph["runtimes"])
