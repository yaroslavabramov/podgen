"""Pin the writer's edit permissions when a run starts."""

from podgen.domain.errors import ContractError
from podgen.writing.prompts.composition import render

KEY = "revision_context_contract"
COMPACT_VERSION = "script-edit-assignment/3"
DIALOGUE_VERSION = "script-edit-assignment/7"
SOLO_VERSION = "script-edit-assignment/5"


def solo_guidance():
    """Pin the wording before the reviews determine which operations are available."""
    return {
        key: render(f"solo/author-revision.md#{key}").strip()
        for key in ("first", "after-cuts", "development", "structural", "shortfall")
    }


def apply_solo_guidance(instructions, blocks, operation):
    parts = [instructions.rstrip()]
    if operation["mode"] == "structural":
        parts.append(blocks["structural"])
    if "replace_whole" in operation:
        parts.append(blocks["development"])
    first = operation["script_version"] == 0
    if "shortfall" in operation:
        parts.append(blocks["shortfall"])
    elif first:
        parts.append(blocks["first"])
    if first:
        parts.append(blocks["after-cuts"])
    return "\n\n".join(parts)


def from_manifest(manifest):
    value = manifest.get(KEY)
    if value not in (None, COMPACT_VERSION, DIALOGUE_VERSION, SOLO_VERSION):
        raise ContractError("unsupported_revision_context_contract")
    return value
