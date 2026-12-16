"""Commit terminal source metadata after the original and extraction receipts."""

from uuid import UUID

from podgen.domain.acquisition import AcquisitionResult
from podgen.persistence import artifact_batch
from podgen.persistence.archive_authorization import archive_write
from podgen.persistence.artifact_preparation import PreparedPublication
from podgen.persistence.publication_plan import PublicationBatch


def finish(repo, project, results: dict[UUID, AcquisitionResult | PublicationBatch]):
    pending = [item for item in results.values() if isinstance(item, PublicationBatch)]
    if not pending:
        return results
    prepared = PreparedPublication(repo.objects, project)
    artifacts, profiles, external, records = [], set(), {}, []
    for plan in pending:
        # Each document owns its source and representation. Only a processing
        # profile, keyed by its configuration digest, can occur more than once.
        for node in plan.artifacts:
            if node.kind == "ProcessingProfile":
                if node.key in profiles:
                    continue
                profiles.add(node.key)
            artifacts.append(node)
        for ref in plan.prepared.blobs:
            plan.prepared.require(repo, project, ref)
            prepared.blobs.add(ref)
        external.update(plan.external_artifacts)
        records.extend(plan.runtimes)
    batch = PublicationBatch(
        artifacts=tuple(artifacts),
        runtimes=tuple(records),
        external_artifacts=external,
        prepared=prepared,
    )

    def write(tx):
        values = artifact_batch.publish(repo, tx, project, batch)
        return {
            operation: AcquisitionResult.model_validate(values.payloads[str(operation)])
            if isinstance(item, PublicationBatch)
            else item
            for operation, item in results.items()
        }

    return archive_write(repo, project, write)
