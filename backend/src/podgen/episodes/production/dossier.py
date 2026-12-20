"""Select the initial research brief once, without rewriting show or episode settings."""

from importlib.resources import files

from podgen.domain.errors import ContractError

KEY = "initial_research_brief"
CONFIGURED = "episode-dossier/1"
CURRENT = "episode-dossier/2"


def select(configured: str | None) -> str:
    if configured is None:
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
