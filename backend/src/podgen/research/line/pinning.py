"""Whether a run's own researchers answer its material requests instead of hosted research."""

from podgen.domain.errors import ContractError

KEY = "supplemental_research"
# Open questions go to Exa; questions bound to script turns go to the line researcher.
VERSION = "line-research/5"


def validate(value):
    if value not in (None, VERSION):
        raise ContractError("unsupported_supplemental_research")
    return value


def from_manifest(manifest):
    return validate((manifest or {}).get(KEY))
