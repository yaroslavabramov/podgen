"""Read private writing records and their attached files by project and record ID."""

from copy import deepcopy
from itertools import batched

from podgen.domain.contracts.common import BlobRef, RuntimeRef
from podgen.domain.errors import AccessDenied, ContractError
from podgen.domain.references import walk_values
from podgen.persistence.access_facts import access_facts
from podgen.persistence.blob_staging import verify
from podgen.persistence.execution.descriptors import DescriptorCache
from podgen.persistence.read_authorization import (
    checked_node,
    read_connection,
    read_operation,
)


class ExecutionArchiveAdapter:
    def __init__(self, repo, project, *, prefetch_bytes=False):
        self.prefetch_bytes = prefetch_bytes
        self.repo, self.project = repo, project

    def authorize(self, tx):
        from podgen.persistence.project_access import require_evaluation

        require_evaluation(self.repo, tx, self.project)

    def read_operation(self):
        return read_operation(self.repo)

    def read(self, reference):
        return self.read_many([reference])[0]

    def read_many(self, references):
        refs = tuple(references)
        if len(refs) > 64:
            raise ContractError("private_archive_batch_too_large")
        if not refs:
            return []
        with read_connection(self.repo) as tx:
            bodies = self._cache(tx, bodies=True)
            values = {ref: deepcopy(bodies.get(ref)) for ref in dict.fromkeys(refs)}
            pending = [ref for ref, value in values.items() if value is None]
            if pending:
                for row in self._rows(tx, pending, include_payload=True):
                    ref = RuntimeRef(record_id=row["record_id"], record_kind=row["record_kind"])
                    values[ref] = self._decode(tx, row)[0]
                    bodies.remember(ref, values[ref])
                published = [ref for ref in pending if values[ref] is None]
                if published:
                    for ref, record in zip(
                        published, read_published(self.repo, self.project, published), strict=True
                    ):
                        values[ref] = record
                        bodies.remember(ref, record)
            return [values[ref] for ref in refs]

    def _rows(self, tx, refs, *, include_payload):
        from .metadata_access import entries

        rows = entries(
            self.repo,
            tx,
            self.project,
            refs,
            include_payload=include_payload,
            prefetch_bytes=self.prefetch_bytes,
        )
        kinds = {row["record_id"]: row["record_kind"] for row in rows}
        if any(kinds.get(ref.record_id, ref.record_kind) != ref.record_kind for ref in refs):
            raise AccessDenied()
        return rows

    def _decode(self, tx, row):
        """Expand a shared request context and remember bindings in this read only."""
        payload = row["payload"]
        if payload.get("contract") == "model-request-v1" and "context_parent_ref" in payload:
            payload = dict(payload)
            parent = self.read(RuntimeRef.model_validate(payload.pop("context_parent_ref")))
            payload["context"] = dict(parent["context"], **payload.pop("context_overrides"))
        files = []
        if keys := row["file_keys"]:
            bodies = self._cache(tx, bodies=True)
            wire = dict(zip(keys, row["wire_bytes"], strict=True)) if row.get("wire_bytes") else {}
            for _, _, ref in walk_values(payload):
                if isinstance(ref, BlobRef) and ref.storage_key in keys:
                    files.append(ref.model_dump(mode="json"))
                    if (body := wire.get(ref.storage_key)) is not None:
                        bodies.remember(ref, body)
        reference = RuntimeRef(record_id=row["record_id"], record_kind=row["record_kind"])
        self._cache(tx).remember(reference, files)
        return payload, files

    def authorize_many(self, references):
        with read_connection(self.repo) as tx:
            files = self._cache(tx)
            for batch in batched((ref for ref in references if files.get(ref) is None), 64):
                rows = self._rows(tx, batch, include_payload=False)
                private = {row["record_id"] for row in rows}
                published = [ref for ref in batch if ref.record_id not in private]
                if published:
                    self.repo.authorize_runtime_many(self.project, published)

    def read_blob(self, reference, blob):
        from .objects import read

        with read_connection(self.repo) as tx:
            files = self._cache(tx)
            grants = files.get(reference)
            if grants is None:
                rows = self._rows(tx, [reference], include_payload=True)
                if rows:
                    _, grants = self._decode(tx, rows[0])
            if grants is not None:
                if blob.model_dump(mode="json") not in grants:
                    raise AccessDenied()
                body = self._cache(tx, bodies=True).get(blob)
                if body is None:
                    return read(tx, self.project, blob)
                verify(body, blob)
                return body
        return self.repo.read_runtime_blob(self.project, reference, blob)

    def _cache(self, tx, *, bodies=False):
        return checked_node(
            self.repo,
            tx,
            ("private_archive_snapshot_bodies" if bodies else "private_archive_snapshot", self.project),
            lambda: (
                DescriptorCache(max_entries=256, max_entry_bytes=2 * 1024 * 1024)
                if bodies
                else DescriptorCache(max_entries=256)
            ),
        )


def read_published(repo, project, refs):
    """Published outputs have normal project references. No private file access is needed."""
    from .semantic import restore_locators

    with read_connection(repo) as tx:
        rows = repo.get_runtime_many(project, refs)
        sources = access_facts(repo, tx).runtimes.semantic_sources
        return [
            restore_locators(row) if sources[project, ref.record_id] else row
            for ref, row in zip(refs, rows, strict=True)
        ]
