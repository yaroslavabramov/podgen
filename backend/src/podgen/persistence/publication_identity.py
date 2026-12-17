"""Recover existing IDs before resolving any dependent immutable payload."""

from uuid import UUID

from podgen.domain.contracts.common import ArtifactRef
from podgen.domain.errors import Conflict, ContractError

from .database import bounded_rows


def resolve(tx, project, batch):
    previous = (
        {
            row["operation_id"]: row
            for row in bounded_rows(
                tx,
                "SELECT * FROM artifact_revisions WHERE project_id=:p AND operation_id=ANY(:ids)",
                [node.operation_id for node in batch.artifacts],
                p=project,
            )
        }
        if batch.artifacts
        else {}
    )
    artifacts = dict(batch.external_artifacts)
    runtimes = batch.external_runtimes | {node.key: node.ref for node in batch.runtimes}
    pending = list(batch.artifacts)
    while pending:
        ready = [node for node in pending if node.identity_of is None or node.identity_of in artifacts]
        if not ready:
            raise ContractError("cyclic_publication_identity")
        for node in ready:
            old = previous.get(node.operation_id)
            body = node.payload if node.kind == "SourceRevision" else None
            identity = (
                UUID(body["source_id"])
                if body is not None
                else (artifacts[node.identity_of].artifact_id if node.identity_of else node.artifact_id)
            )
            if body is not None and (
                node.artifact_id is not None
                and identity != node.artifact_id
                or node.identity_of
                and identity != artifacts[node.identity_of].artifact_id
            ):
                raise ContractError("source_identity_mismatch")
            if old is not None:
                if old["kind"] != node.kind:
                    raise Conflict("operation_id_reused_with_different_input")
                artifacts[node.key] = ArtifactRef(
                    **{key: old[key] for key in ("artifact_id", "revision_id", "kind")}
                )
            else:
                artifacts[node.key] = ArtifactRef(
                    artifact_id=identity or node.allocated_artifact_id,
                    revision_id=node.revision_id,
                    kind=node.kind,
                )
            pending.remove(node)
    return previous, artifacts, runtimes


def runtime_inputs(repo, tx, project, nodes, records, roots, identities):
    """Load existing outputs and their journal parents in the same bounded read."""
    prior = identities.require(tx, project, records) if identities is not None else {}
    pending = roots - records.keys() if identities is not None else roots | records.keys()
    if roots and pending:
        from .acquisition_reads import publication_inputs

        found = publication_inputs(repo, tx, project, pending)
    else:
        found = {
            row["record_id"]: row
            for row in bounded_rows(
                tx,
                "SELECT * FROM runtime_records WHERE project_id=:p AND record_id=ANY(:ids)",
                pending,
                p=project,
            )
        }
    if identities is None:
        prior = {key: row for key, row in found.items() if key in records}
    for node in nodes:
        key = node.ref.record_id
        if key not in prior:
            continue
        fields = ("record_kind", "payload", "audience")
        if node.journal is not None:
            fields += ("reference_policy", "journal_binding", "journal_fingerprint")
        if not node.replay or any(prior[key].get(field) != records[key][field] for field in fields):
            raise Conflict("runtime_id_reused_with_different_input")
    return prior, found | records
