"""The model-facing role projection pinned by each writing run."""

from podgen.domain.errors import ContractError

V9 = "editorial-role-projections/9"
CURRENT = V9


def validate_version(value):
    if value != V9:
        raise ContractError("unknown_role_projection_version")
    return value


def manifest_version(manifest):
    return validate_version(manifest.get("role_projection_version"))
