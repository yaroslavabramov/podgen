"""Editable current Markdown composition for writing roles."""

from dataclasses import dataclass

from . import composition


@dataclass(frozen=True)
class RoleInstructions:
    version: str
    body: str


def load_role(role, format="solo"):
    text = composition.body(role, format)
    return RoleInstructions(composition.identity(role, text), text)
