"""Writing step data and references to captured provider bytes."""

from dataclasses import dataclass, field
from uuid import UUID, uuid4, uuid5

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import BlobRef, RuntimeRef


def operation_id(step_id, operation, *identity):
    return uuid5(step_id, f"private/3/{operation}/{digest(list(identity))}")


@dataclass(frozen=True)
class PrivateBytes:
    reference: BlobRef
    body: bytes


@dataclass(frozen=True)
class SemanticResult:
    reference: RuntimeRef
    payload: dict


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
    objects: tuple[PrivateBytes, ...] = ()
    semantic_result: SemanticResult | None = None
    remaining_before_submit: int | None = None
    usage: dict[UUID, dict[str, int]] = field(default_factory=dict)
