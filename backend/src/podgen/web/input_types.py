"""Shared strict scalar contracts for web requests."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

Nonempty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10000)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")
