"""Shared synchronous boundary between durable model tools and asynchronous acquisition."""

from collections.abc import Callable
from dataclasses import dataclass, field
from hashlib import sha256
from typing import Protocol
from uuid import UUID

from podgen.domain.contracts.common import ArtifactRef, RuntimeRef
from podgen.domain.errors import ContractError
from podgen.persistence.text_source import VerifiedText


@dataclass(frozen=True)
class SourceAdmission:
    source_id: str
    title: str
    text: str | VerifiedText
    sha256: str
    reference: ArtifactRef | RuntimeRef
    catalog: dict = field(default_factory=dict)

    def check_identity(self):
        if isinstance(self.text, VerifiedText):
            actual = self.text.sha256
        else:
            actual = sha256(self.text.encode()).hexdigest()
        if self.sha256 != actual:
            raise ContractError("source_admission_hash_mismatch")

    def verify(self):
        self.check_identity()
        if isinstance(self.text, VerifiedText):
            self.text.verify()


@dataclass(frozen=True)
class MaterialResolution:
    # Model-visible result excludes raw document text. Full text is admitted separately.
    result: dict
    admissions: tuple[SourceAdmission, ...] = ()


class MaterialResolver(Protocol):
    """resolve supplies a complete ordered catalog on update, or no admissions on no change.

    The internal single-document acquisition result carries that document only.
    The writer receives a catalog after the complete request has been resolved.
    """

    def restore(self, *, run_id: UUID, guard: Callable[[], None]) -> tuple[SourceAdmission, ...]: ...

    def resolve(
        self,
        name: str,
        arguments: dict,
        *,
        operation_id: UUID,
        run_id: UUID,
        guard: Callable[[], None],
    ) -> MaterialResolution: ...
