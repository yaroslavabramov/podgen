"""Persist ready acquisition receipts together, before their workers advance."""

import asyncio
import io
from collections.abc import Callable
from dataclasses import dataclass

from podgen.domain.contracts.common import BlobRef
from podgen.domain.errors import Conflict
from podgen.persistence import artifact_batch
from podgen.persistence.acquisition_contracts import JournalBinding
from podgen.persistence.blob_publication import publish_staged
from podgen.persistence.blob_registration import PrivateBlob
from podgen.persistence.blob_staging import StagedBlob
from podgen.persistence.publication_plan import PublicationBatch, RuntimeNode


class RestrictedSourceBytes(ValueError):
    def __init__(self):
        super().__init__("source_bytes_private")


@dataclass
class _Receipt:
    binding: JournalBinding
    staged: StagedBlob
    build: Callable[[BlobRef], dict]
    error: Exception | None = None

    def node(self, blob):
        ref = self.binding.reference()
        return RuntimeNode(str(ref.record_id), ref, self.build(blob), journal=self.binding)


class ReceiptBatch:
    """A window owns at most one staged item per active worker, never a backlog."""

    def __init__(self, repo, project, *, shared=False):
        self.repo, self.project, self.shared = repo, project, shared
        self.ready = []

    async def save(self, binding, body, media_type, build):
        with self.repo.objects.stage(self.project, io.BytesIO(body), media_type) as staged:
            item = _Receipt(binding, staged, build)
            group = self.ready
            group.append(item)
            try:
                if self.shared:
                    # Join only workers ready in this event-loop turn. Never
                    # wait for another download or extractor to finish.
                    await asyncio.sleep(0)
            finally:
                # The first resuming worker publishes before any staging file
                # can close, including on task cancellation.
                if self.ready is group:
                    self.ready = []
                    self._commit(group)
            if item.error is not None:
                raise item.error

    def _commit(self, group):
        def publish(tx, refs):
            nodes = tuple(item.node(blob) for item, blob in zip(group, refs, strict=True))
            artifact_batch.publish(self.repo, tx, self.project, PublicationBatch(runtimes=nodes))

        try:
            publish_staged(
                self.repo, self.project, [item.staged for item in group], publish=publish, public_only=True
            )
        except PrivateBlob:
            # The database rolled back the group. Keep the private document
            # unavailable without discarding unrelated public originals.
            if len(group) == 1:
                group[0].error = RestrictedSourceBytes()
            else:
                for item in group:
                    self._commit([item])
        except Exception as error:
            if isinstance(error, Conflict) and error.code == "runtime_id_reused_with_different_input":
                error = Conflict("source_acquisition_record_changed")
            for item in group:
                item.error = error
