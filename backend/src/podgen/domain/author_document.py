"""A frozen source document as the writing roles read it."""

from dataclasses import dataclass

from .contracts.common import RuntimeRef


@dataclass(frozen=True)
class AuthorDocument:
    path: str
    text: str
    sha256: str
    ref: RuntimeRef
