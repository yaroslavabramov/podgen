"""Versioned private projections. Runtime-shaped aliases are never generic read grants."""

from copy import deepcopy
from uuid import UUID

from podgen.domain.contracts.common import BlobRef
from podgen.domain.errors import AccessDenied, ContractError
from podgen.domain.references import walk_values
from podgen.persistence.access_facts import access_facts
from podgen.persistence.blob_staging import verify
from podgen.persistence.execution.descriptors import DescriptorCache
from podgen.persistence.execution.reads import current_inputs
from podgen.persistence.read_authorization import (
    authorization_state,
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

    def _private_many(self, references, *, include_payload=True):
        return _private_many(self.repo, self, references, include_payload=include_payload)

    def _load(self, references, *, include_payload=True):
        if len(references) > 64:
            raise ContractError("private_archive_batch_too_large")
        if not references:
            return {}
        with read_connection(self.repo) as tx:
            # These grants belong only to this exact authorization snapshot.
            # Remote object I/O and publication clear it through ReadOperation.
            cache = self._cache(tx)
            bodies = self._cache(tx, bodies=True)
            result, pending = {}, []
            for ref in references:
                key = (ref.record_id, ref.record_kind, include_payload)
                saved = bodies.get(key)
                if saved is None and not include_payload:
                    saved = bodies.get((ref.record_id, ref.record_kind, True))
                    if saved is None and cache.get((ref.record_id, ref.record_kind, "authorized")):
                        saved = ({}, None)
                if saved is None:
                    pending.append(ref)
                else:
                    result[ref.record_id] = deepcopy(saved)
            if not pending:
                return result
            from .metadata_access import entries as read_entries

            entries = read_entries(
                self.repo,
                tx,
                self.project,
                pending,
                include_payload=include_payload,
                prefetch_bytes=self.prefetch_bytes,
            )
            result.update(self._decode(tx, entries, references, include_payload=include_payload))
            return result

    def _decode(self, tx, entries, references, *, include_payload, remember_bodies=True):
        """Render only the requested aliases of the caller's authorized rows."""
        cache, bodies = self._cache(tx), self._cache(tx, bodies=True)
        result = {}
        requested = {}
        for ref in references:
            if ref.record_id in requested and requested[ref.record_id] != ref.record_kind:
                raise AccessDenied()
            requested[ref.record_id] = ref.record_kind
        for row in entries:
            if row["projection_version"] != 3:
                raise ContractError("unsupported_private_archive_projection")
            payloads = row["archive_payloads"] if include_payload else [None] * len(row["archive_views"])
            owned = {}
            if include_payload:
                owned = {key: BlobRef.model_validate(value) for key, value in row["owned_objects"].items()}
                if row.get("wire_bytes"):
                    for key, body in zip(sorted(owned), row["wire_bytes"], strict=True):
                        if body is not None:
                            bodies.remember(owned[key], body)
            for view, payload in zip(row["archive_views"], payloads, strict=True):
                identity = UUID(view["record_id"])
                if identity in requested:
                    if view["record_kind"] != requested[identity]:
                        raise AccessDenied()
                    if include_payload:
                        from .projections import render

                        payload = render(self, view, payload)
                    result[identity] = ({"owned_objects": row.get("owned_objects", {})}, payload)
                    cache.remember((identity, view["record_kind"], "authorized"), True)
                    if include_payload:
                        grants = [
                            ref.model_dump(mode="json")
                            for _, _, ref in walk_values(payload)
                            if isinstance(ref, BlobRef) and ref in owned.values()
                        ]
                        cache.remember((identity, view["record_kind"], "blob_bindings"), grants)
                    if remember_bodies:
                        bodies.remember((identity, view["record_kind"], include_payload), result[identity])
        return result

    def read_many(self, references):
        """Resolve private aliases and generic records in a single metadata snapshot."""
        refs = tuple(references)
        if len(refs) > 64:
            raise ContractError("private_archive_batch_too_large")
        if not refs:
            return []
        # Only an enclosing, repeatable read can reuse an authorized result.
        # A one-off read, locked cursor or publication has no such lifetime.
        state = authorization_state(self.repo)
        reuse = state is not None and state.owner is not None and state.owner.lock is None
        return _read_records(self.repo, self, refs, reuse=reuse)

    def _records(self, tx, refs, *, reuse):
        from .semantic import restore_locators

        bodies = self._cache(tx, bodies=True) if reuse else None
        values, pending = {}, []
        for ref in dict.fromkeys(refs):
            saved = bodies.get((ref.record_id, ref.record_kind, "runtime")) if bodies else None
            if saved is None:
                pending.append(ref)
            else:
                values[ref] = deepcopy(saved)
        found = self._private_many(pending)
        generic = []
        for ref in pending:
            if ref.record_id in found:
                values[ref] = found[ref.record_id][1]
            else:
                generic.append(ref)
        if generic:
            rows = self.repo.get_runtime_many(self.project, generic)
            sources = access_facts(self.repo, tx).runtimes.semantic_sources
            for ref, row in zip(generic, rows, strict=True):
                # A literal legacy marker is content. Only a real v3 publication
                # link authorizes decoding its projection.
                if sources[self.project, ref.record_id]:
                    row = restore_locators(row)
                values[ref] = row
                if bodies:
                    bodies.remember((ref.record_id, ref.record_kind, "runtime"), row)
        return [values[ref] for ref in refs]

    def read(self, reference):
        return self.read_many([reference])[0]

    def authorize_many(self, references):
        """Recheck a complete batch after I/O without loading its semantic bodies."""
        references = list(references)
        with read_operation(self.repo):
            for offset in range(0, len(references), 64):
                batch = references[offset : offset + 64]
                found = self._private_many(batch, include_payload=False)
                legacy = [ref for ref in batch if ref.record_id not in found]
                if legacy:
                    self.repo.authorize_runtime_many(self.project, legacy)

    def read_blob(self, reference, blob):
        with read_operation(self.repo):
            if not self._private_binding(reference, blob):
                return self.repo.read_runtime_blob(self.project, reference, blob)
            from .objects import read

            with read_connection(self.repo) as tx:
                body = self._cache(tx, bodies=True).get(blob)
                if body is None:
                    return read(tx, self.project, blob)
                verify(body, blob)
                return body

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

    def _private_binding(self, reference, blob):
        with read_connection(self.repo) as tx:
            grants = self._cache(tx).get((reference.record_id, reference.record_kind, "blob_bindings"))
            if grants is not None:
                if blob.model_dump(mode="json") not in grants:
                    raise AccessDenied()
                return True
        found = self._private_many([reference])
        if reference.record_id not in found:
            return False
        self._binding(found[reference.record_id], blob)
        return True

    @staticmethod
    def _binding(entry_payload, blob):
        row, payload = entry_payload
        if not any(isinstance(ref, BlobRef) and ref == blob for _, _, ref in walk_values(payload)):
            raise AccessDenied()
        owned = row["owned_objects"]
        if not any(BlobRef.model_validate(ref) == blob for ref in owned.values()):
            # Borrowed source bytes are accessed by their source owner, never by
            # piggybacking a locator on an execution event.
            raise AccessDenied()


@current_inputs
def _private_many(repo, archive, references, *, include_payload=True):
    return archive._load(references, include_payload=include_payload)


@current_inputs
def _read_records(repo, archive, refs, *, reuse):
    # If one root needs a refresh, restart the whole mixed batch. An alias
    # authorized in a discarded snapshot cannot escape with the other values.
    with read_connection(repo) as tx:
        return archive._records(tx, refs, reuse=reuse)
