"""Select the initial research brief once, without rewriting show or episode settings."""

from hashlib import sha256
from importlib.resources import files

from podgen.domain.errors import ContractError

KEY = "initial_research_brief"
CONFIGURED = "episode-dossier/1"
CURRENT = "episode-dossier/2"

# Pre-versioning installations copied the entire stock instruction into every preset.
# Identify only that exact template, using the same trailing-space rule as hosted.brief.
_PRESET_V1 = "78af39f06f9a02c7d97774c18ac44c4c91cf365c94ea1abd9ed89ed939238b90"


def select(configured: str | None) -> str:
    if configured is None or sha256(configured.rstrip().encode()).hexdigest() == _PRESET_V1:
        return CURRENT
    return CONFIGURED


def instructions(version: str, configured: str | None = None) -> str:
    if version == CONFIGURED:
        if configured is None:
            raise ContractError("episode_configured_research_brief_missing")
        return configured
    if version == "episode-dossier/2":
        return (
            files("podgen.research").joinpath("prompts", "dossier-v2.md").read_text(encoding="utf-8").rstrip()
        )
    raise ContractError("episode_research_brief_version_unknown")
