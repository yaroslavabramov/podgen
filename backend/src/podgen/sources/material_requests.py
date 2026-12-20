"""Shared synchronous boundary between durable model tools and asynchronous acquisition."""

from dataclasses import dataclass, field
from hashlib import sha256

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
