"""Model-facing material for the writer acting on two independent readings."""

from podgen.domain.errors import ContractError

from ..projection_versions import V9, manifest_version
from .contracts import VERSION as ADDRESSED_REVISION

KEY = "revision_context_contract"
VERSION = "script-edit-assignment/1"
REQUIRED_VERSION = "script-edit-assignment/2"
COMPACT_VERSION = "script-edit-assignment/3"
DIALOGUE_VERSION = "script-edit-assignment/4"


def compact_assignment(version):
    return version in (COMPACT_VERSION, DIALOGUE_VERSION)


def required_assignment(version):
    return version == REQUIRED_VERSION or compact_assignment(version)


def from_manifest(manifest):
    value = manifest.get(KEY)
    if value is not None and (
        value not in (VERSION, REQUIRED_VERSION, COMPACT_VERSION, DIALOGUE_VERSION)
        or manifest_version(manifest) != V9
        or manifest.get("script_revision_contract") != ADDRESSED_REVISION
    ):
        raise ContractError("unsupported_revision_context_contract")
    if required_assignment(value) and manifest.get("behavior_profile") != "production/1":
        raise ContractError("unsupported_revision_context_contract")
    return value
