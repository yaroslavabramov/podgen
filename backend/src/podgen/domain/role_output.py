"""Shared strict types for editorial assignments and generated role output."""

from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints


def _nonblank(value: str) -> str:
    if not value.strip():
        raise ValueError("text_must_not_be_blank")
    return value


# Validate presence without trimming or imposing semantic size limits.
FullText = Annotated[str, StringConstraints(min_length=1), AfterValidator(_nonblank)]


class RoleOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, allow_inf_nan=False)
