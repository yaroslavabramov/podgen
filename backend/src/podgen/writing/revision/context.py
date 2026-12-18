"""How the writer receives the two readings: compact tasks, with reply offers for dialogue."""

from podgen.domain.errors import ContractError

KEY = "revision_context_contract"
COMPACT_VERSION = "script-edit-assignment/3"
DIALOGUE_VERSION = "script-edit-assignment/4"


def from_manifest(manifest):
    value = manifest.get(KEY)
    if value not in (None, COMPACT_VERSION, DIALOGUE_VERSION):
        raise ContractError("unsupported_revision_context_contract")
    return value
