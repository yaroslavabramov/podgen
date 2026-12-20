from typing import Literal

from pydantic import JsonValue, model_validator

from .common import (
    UUID,
    ArtifactRef,
    BlobRef,
    Contract,
    NonNegativeInt,
    RuntimeRef,
    Text,
    Timestamp,
)


class ResponseMetadata(Contract):
    status: int
    content_type: Text
    etag: str | None = None
    last_modified: str | None = None


class SourceDate(Contract):
    value: Text
    precision: Literal["day", "month", "year", "timestamp", "unknown"]
    basis: Text


class Applicability(Contract):
    valid_from: str | None = None
    valid_until: str | None = None
    geographic_scope: str | None = None


class SourceRights(Contract):
    access_class: Text
    storage_policy_ref: ArtifactRef
    publication_policy_ref: ArtifactRef


class SourceRevision(Contract):
    source_id: UUID
    original_blob: BlobRef
    requested_uri: Text
    resolved_uri: Text
    redirect_chain: list[str]
    acquired_at: Timestamp
    response_metadata: ResponseMetadata
    title: str | None = None
    creators: list[str]
    publisher: str | None = None
    language: str | None = None
    published_at: SourceDate | None = None
    modified_at: SourceDate | None = None
    applicability: Applicability | None = None
    acquisition_kind: Literal["http", "browser_snapshot", "browser_download", "upload", "connector"]
    acquisition_record_ref: RuntimeRef
    rights: SourceRights
    source_metadata_evidence: list[dict[str, JsonValue]]
    limitations: list[str]


class Extractor(Contract):
    profile_ref: ArtifactRef
    name: Text
    version: Text
    configuration_hash: Text
    model_profile_ref: ArtifactRef | None = None


class RepresentationBlock(Contract):
    block_id: UUID
    kind: Text
    parent_id: UUID | None = None
    text_range: tuple[NonNegativeInt, NonNegativeInt] | None = None
    original_anchor: dict[str, JsonValue]
    warnings: list[str]


class ExtractionReport(Contract):
    coverage: Literal["complete", "partial", "unknown"]
    missing_regions: list[str]
    reading_order_issues: list[str]
    warnings: list[str]


class DatasetField(Contract):
    field_id: Text
    source_name: Text
    type: Literal["string", "integer", "decimal", "boolean", "date", "datetime", "json"]
    nullable: bool
    unit: str | None = None
    timezone: str | None = None


class DatasetSchema(Contract):
    fields: list[DatasetField]
    null_rules: dict[str, JsonValue]
    decimal_locale: Text
    record_identity_rule: Text


class SourceRepresentation(Contract):
    source_revision_ref: ArtifactRef
    representation_kind: Literal[
        "html_text", "document_layout", "table", "dataset", "transcript", "translation"
    ]
    content_blob: BlobRef
    canonical_text_blob: BlobRef | None = None
    extractor: Extractor
    normalization_version: Text
    blocks: list[RepresentationBlock]
    extraction_report: ExtractionReport
    derived_from_representation_ref: ArtifactRef | None = None
    language: Text
    is_transformation: bool
    dataset_schema: DatasetSchema | None = None

    @model_validator(mode="after")
    def dataset(self):
        if self.representation_kind == "dataset" and self.dataset_schema is None:
            raise ValueError("dataset_schema_required")
        return self
