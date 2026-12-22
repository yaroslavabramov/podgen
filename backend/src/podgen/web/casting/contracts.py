"""Editable product data, kept separate from immutable model-facing host records."""

from typing import Literal

from pydantic import Field, model_validator

from ..input_types import Input, Nonempty, Title


class HostInput(Input):
    id: Literal["host-1", "host-2"]
    name: Title
    voice_id: str = Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9_.-]+$")
    role: Literal["teller", "listener"]
    manner: Nonempty
    manner_preset: Literal["thoughtful", "curious", "ironic", "warm", "dry", "journalist"] | None = None


class CastInput(Input):
    version: Literal["show-cast/1"] = "show-cast/1"
    hosts: list[HostInput] = Field(min_length=1, max_length=2)
    relationship: Nonempty
    relationship_preset: Literal["friends", "colleagues", "guest", "longtime_colleagues"] | None = None

    @model_validator(mode="after")
    def roles(self):
        if len({host.id for host in self.hosts}) != len(self.hosts):
            raise ValueError("Host identities must be unique")
        if len({host.name.casefold() for host in self.hosts}) != len(self.hosts):
            raise ValueError("Use different names for the hosts")
        if sorted(host.role for host in self.hosts) != (
            ["teller"] if len(self.hosts) == 1 else ["listener", "teller"]
        ):
            raise ValueError("Choose one storyteller and one listening host")
        return self
