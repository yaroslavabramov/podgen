"""Derive document inputs and storage relations from validated acquisition models."""

from podgen.domain.acquisition import AcquisitionRequest, AcquisitionResult, ReExtractionRequest
from podgen.domain.contracts.common import ArtifactRef, BlobRef
from podgen.domain.errors import ContractError
from podgen.domain.references import walk_values

from .acquisition_contracts import (
    DocumentOutcome,
    ExtractedReceipt,
    JournalBinding,
    OriginalReceipt,
    validate,
)

VERSION = "acquisition-journal/2"
SOURCE = "source-document/2"


def request_inputs(request):
    if request.profile_ref.kind != "ProcessingProfile":
        raise ContractError("acquisition_profile_kind_mismatch")
    if isinstance(request, ReExtractionRequest):
        if request.source_revision_ref.kind != "SourceRevision":
            raise ContractError("acquisition_source_kind_mismatch")
        return [request.profile_ref, request.source_revision_ref]
    policies = request.rights.storage_policy_ref, request.rights.publication_policy_ref
    if any(ref.kind != "Policy" for ref in policies):
        raise ContractError("acquisition_policy_kind_mismatch")
    return [request.profile_ref, *policies]


def references(binding, ref, payload):
    """Return inputs required to read or publish this record, and its dependency links."""
    if ref != binding.reference():
        raise ContractError("acquisition_journal_identity_mismatch")
    value = validate(binding, payload)
    if isinstance(value, (AcquisitionRequest, ReExtractionRequest)):
        inputs = request_inputs(value)
        return inputs, inputs[1:]
    if isinstance(value, (OriginalReceipt, ExtractedReceipt)):
        if value.request_ref != JournalBinding(binding.operation_id, "request").reference():
            raise ContractError("acquisition_journal_parent_mismatch")
        if isinstance(value, OriginalReceipt):
            metadata = value.redirect_chain
            blob, parents = value.original_blob, [value.request_ref]
        else:
            metadata = value.metadata.blocks
            blob, parents = value.text_blob, [value.original_ref, value.request_ref]
        if any(walk_values(metadata)):
            raise ContractError("acquisition_journal_reference_unknown")
        return [blob], [blob, *parents]

    inputs, links = [], []
    if isinstance(value, DocumentOutcome):
        sources = [value.source] if value.source else []
    elif isinstance(value, AcquisitionResult):
        sources = value.sources
        links.append(value.acquisition_record_ref)
    else:
        raise ContractError("acquisition_journal_stage_unknown")
    for source in sources:
        if source.source_revision_ref.kind != "SourceRevision" or any(
            item.kind != "SourceRepresentation" for item in source.representation_refs
        ):
            raise ContractError("acquisition_journal_output_kind_mismatch")
        inputs.extend((source.source_revision_ref, *source.representation_refs))
        links.append(source.acquisition_record_ref)
    return inputs, [*inputs, *links]


def add_relations(groups, project, record_id, binding, links):
    for ref in set(links):
        row = dict(project_id=project, record_id=record_id)
        if isinstance(ref, BlobRef):
            groups["runtime_blob_refs"].append(dict(row, **ref.model_dump(), is_owned=True))
        elif isinstance(ref, ArtifactRef):
            groups["runtime_artifact_refs"].append(
                dict(
                    row,
                    **ref.model_dump(),
                    read_required=binding.stage in ("result", "outcome"),
                    privacy_required=True,
                )
            )
        else:
            groups["runtime_runtime_refs"].append(
                dict(
                    row,
                    target_record_id=ref.record_id,
                    record_kind=ref.record_kind,
                    read_required=False,
                    privacy_required=True,
                )
            )
