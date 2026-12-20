from __future__ import annotations

from typing import Annotated, Literal, Union
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
)

Text = Annotated[str, StringConstraints(min_length=1)]
DecimalString = Annotated[str, StringConstraints(pattern=r"^-?(0|[1-9][0-9]*)(\.[0-9]+)?$")]


def checked_timestamp(value: str) -> str:
    from datetime import datetime

    datetime.fromisoformat(value)
    return value


Timestamp = Annotated[
    str,
    StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$"),
    AfterValidator(checked_timestamp),
]

PositiveInt = Annotated[int, Field(gt=0)]
NonNegativeInt = Annotated[int, Field(ge=0)]
ArtifactKind = Literal[
    "Policy",
    "PromptDefinition",
    "ModelProfile",
    "ProcessingProfile",
    "SourceRevision",
    "SourceRepresentation",
]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False, validate_default=True)


class ArtifactRef(Contract):
    artifact_id: UUID
    revision_id: UUID
    kind: ArtifactKind


class RuntimeRef(Contract):
    record_kind: Literal[
        "search_record",
        "tool_execution",
        "context_assembly",
        "user_input",
        "acquisition_record",
        "evaluation_reading",
    ]
    record_id: UUID


class BlobRef(Contract):
    storage_key: Text
    sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    byte_length: NonNegativeInt
    media_type: Text


class ModelProducer(Contract):
    kind: Literal["model"]
    invocation_id: UUID
    profile_ref: ArtifactRef


class CodeProducer(Contract):
    kind: Literal["code"]
    component: Text
    build_id: Text
    operation_id: UUID


class UserProducer(Contract):
    kind: Literal["user"]
    actor_id: UUID
    command_id: UUID


class HumanProducer(Contract):
    kind: Literal["human_review"]
    review_session_id: UUID
    rater_id: UUID


ProducerRef = Annotated[
    Union[ModelProducer, CodeProducer, UserProducer, HumanProducer], Field(discriminator="kind")
]


class ArtifactRevision(Contract):
    ref: ArtifactRef
    schema_version: Literal["1.0"]
    project_id: UUID
    episode_id: UUID | None
    input_refs: list[ArtifactRef]
    payload: dict[str, JsonValue]
    content_hash: str
    producer: ProducerRef
    created_at: Timestamp


def validate_json(value):
    """Reject unsafe JSON before JCS, including lone surrogates and unsafe integers."""
    if isinstance(value, str):
        value.encode("utf-8", errors="strict")
    elif isinstance(value, bool) or value is None:
        pass
    elif isinstance(value, int):
        if abs(value) > 2**53 - 1:
            raise ValueError("unsafe_integer_use_decimal_string")
    elif isinstance(value, float):
        import math

        if not math.isfinite(value):
            raise ValueError("nonfinite_number")
        if value.is_integer() and abs(value) > 2**53 - 1:
            raise ValueError("unsafe_integer_use_decimal_string")
    elif isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str):
                raise ValueError("json_key_must_be_string")
            validate_json(key)
            validate_json(child)
    elif isinstance(value, list):
        for child in value:
            validate_json(child)
    else:
        raise ValueError(f"not_json: {type(value).__name__}")
