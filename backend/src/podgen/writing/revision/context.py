"""Pin the writer's edit permissions when a run starts."""

from podgen.domain.errors import ContractError

KEY = "revision_context_contract"
COMPACT_VERSION = "script-edit-assignment/3"
DIALOGUE_VERSION = "script-edit-assignment/7"
SOLO_VERSION = "script-edit-assignment/5"


def from_manifest(manifest):
    value = manifest.get(KEY)
    if value not in (None, COMPACT_VERSION, DIALOGUE_VERSION, SOLO_VERSION):
        raise ContractError("unsupported_revision_context_contract")
    return value
