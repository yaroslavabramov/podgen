"""Permanent show hosts of a recorded conversation."""

from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from podgen.domain.contracts.common import Contract, DecimalString, Text


class ShowHost(Contract):
    """A permanent host: manner and knowledge, never a topical biography or turn rules."""

    speaker_id: Text
    display_name: Text
    role: Literal["teller", "listener"]
    character: Text
    knowledge_boundary: Text | None = None
    voice_id: Text


class ShowHosts(Contract):
    """Immutable show-level hosts of a recorded conversation; a change is a new revision."""

    contract: Literal["show-hosts/1"] = "show-hosts/1"
    revision_id: UUID
    situation: Text
    hosts: list[ShowHost] = Field(min_length=2, max_length=2)
    # Measured speech rate of this voice pair; converts the plan's seconds into spoken words.
    words_per_second: DecimalString

    @model_validator(mode="after")
    def one_teller_one_listener(self):
        if sorted(host.role for host in self.hosts) != ["listener", "teller"]:
            raise ValueError("show_hosts_require_one_teller_and_one_listener")
        if len({host.speaker_id for host in self.hosts}) != len(self.hosts):
            raise ValueError("show_host_speaker_ids_must_be_unique")
        if Decimal(self.words_per_second) <= 0:
            raise ValueError("show_hosts_speech_rate_must_be_positive")
        if any(host.role == "listener" and not host.knowledge_boundary for host in self.hosts):
            raise ValueError("listening_host_requires_knowledge_boundary")
        return self

    def host(self, role):
        return next(host for host in self.hosts if host.role == role)
