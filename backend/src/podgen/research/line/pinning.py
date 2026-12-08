"""Which researcher answers an untargeted request_research in a run; pinned at manifest creation."""

from podgen.domain.errors import ContractError

KEY = "supplemental_research"
VERSION = "line-research/1"


def validate(value):
    if value not in (None, VERSION):
        raise ContractError("unsupported_supplemental_research")
    return value


def from_manifest(manifest):
    return validate((manifest or {}).get(KEY))
