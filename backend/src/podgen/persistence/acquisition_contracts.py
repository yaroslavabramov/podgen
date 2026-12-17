"""Complete acquisition receipt payload contracts, separate from reference policy."""

from dataclasses import dataclass
from typing import Literal
from uuid import UUID, uuid5

from pydantic import Field, JsonValue, ValidationError, model_validator

from podgen.domain.acquisition import (
    AcquiredSource,
    AcquisitionRequest,
    AcquisitionResult,
    ReExtractionRequest,
)
from podgen.domain.contracts.common import BlobRef, Contract, RuntimeRef, Text
from podgen.domain.errors import ContractError


@dataclass(frozen=True)
class JournalBinding:
    operation_id: UUID
    stage: str
    role: str = ""

    def key(self):
        return self.stage if not self.role else self.role + ":" + self.stage

    def reference(self):
        return RuntimeRef(record_kind="acquisition_record", record_id=uuid5(self.operation_id, self.key()))

    def wire(self):
        return dict(operation_id=str(self.operation_id), stage=self.stage, role=self.role)


ROLES = ("original", "mediawiki", "jina", "promoted_pdf", "browser")


class OriginalReceipt(Contract):
    contract: Literal["source-received-original/1"]
    request_ref: RuntimeRef
    role: Literal["original", "mediawiki", "jina", "promoted_pdf", "browser"]
    original_blob: BlobRef
    requested_url: Text
    resolved_url: Text
    redirect_chain: list[dict[str, JsonValue]]
    status_code: int
    headers: dict[str, str]
    acquired_at: Text
    acquisition_kind: Literal["http", "browser_snapshot", "browser_download", "upload", "connector"]
    limitations: list[str]


class ExtractionMetadata(Contract):
    name: Text
    version: Text
    title: str | None = None
    published_date: str | None = None
    coverage: Literal["complete", "partial", "unknown"] = "unknown"
    warnings: list[str] = Field(default_factory=list)
    blocks: list[dict[str, JsonValue]] = Field(default_factory=list)
    is_transformation: bool = False


class ExtractedReceipt(Contract):
    request_ref: RuntimeRef
    original_ref: RuntimeRef
    text_blob: BlobRef
    metadata: ExtractionMetadata


class DocumentOutcome(Contract):
    transfer_failure: Literal["size_limit", "timeout", "incomplete"] | None = None
    source: AcquiredSource | None
    diagnostics: list[str] | None = None

    @model_validator(mode="after")
    def failure_diagnostics(self):
        if self.source is None and self.diagnostics is None:
            raise ValueError("failed fetch requires diagnostics")
        return self


def validate(binding, payload):
    if (binding.stage in ("request", "result")) != (binding.role == "") or (
        binding.role and binding.role not in ROLES
    ):
        raise ContractError("acquisition_journal_role_invalid")
    models = dict(
        original=OriginalReceipt,
        extracted=ExtractedReceipt,
        outcome=DocumentOutcome,
        result=AcquisitionResult,
    )
    try:
        if binding.stage == "request":
            model = (
                ReExtractionRequest
                if payload.get("contract") == "source-reextraction-request/1"
                else AcquisitionRequest
            )
        else:
            model = models[binding.stage]
        value = model.model_validate(payload)
        if binding.stage == "request" and value.operation_id != binding.operation_id:
            raise ValueError("request owner mismatch")
        if binding.stage == "original" and value.role != binding.role:
            raise ValueError("original role mismatch")
        if binding.stage == "outcome" and value.source is not None and value.source.role != binding.role:
            raise ValueError("outcome role mismatch")
        return value
    except (ValidationError, KeyError, ValueError, TypeError) as error:
        raise ContractError("acquisition_journal_payload_invalid", str(error)) from error
