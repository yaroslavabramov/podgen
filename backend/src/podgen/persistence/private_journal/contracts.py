"""Writing step data and references to captured provider bytes."""

import hashlib
from dataclasses import dataclass, field
from uuid import UUID, uuid4, uuid5

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import BlobRef, RuntimeRef
from podgen.domain.errors import ContractError


def operation_id(step_id, operation, *identity):
    return uuid5(step_id, f"private/3/{operation}/{digest(list(identity))}")


@dataclass(frozen=True)
class PrivateBytes:
    reference: BlobRef
    body: bytes

    def __post_init__(self):
        if not isinstance(self.body, bytes) or (
            len(self.body) != self.reference.byte_length
            or hashlib.sha256(self.body).hexdigest() != self.reference.sha256
        ):
            raise ContractError("private_object_content_mismatch")


@dataclass(frozen=True)
class PrivateObjectUse:
    reference: BlobRef
    owner_entry_id: UUID


@dataclass(frozen=True)
class SemanticResult:
    reference: RuntimeRef
    payload: dict
    source_entries: tuple[UUID, ...]


@dataclass
class Step:
    """The row being written and its associated immutable request/response records."""

    run_id: UUID
    attempt_id: UUID
    input_set_id: UUID
    kind: str
    attempt: dict | None = None
    physical: dict | None = None
    state: dict = field(default_factory=dict)
    entry_id: UUID = field(default_factory=uuid4)
    operation_id: UUID = field(default_factory=uuid4)
    step_id: UUID | None = None
    step_index: int | None = None
    views: tuple = ()
    objects: dict[str, PrivateBytes | PrivateObjectUse] = field(default_factory=dict)
    parents: tuple = ()
    action: bool = False
    semantic_result: SemanticResult | None = None
    remaining_before_submit: int | None = None
    usage: dict[UUID, dict[str, int]] = field(default_factory=dict)
